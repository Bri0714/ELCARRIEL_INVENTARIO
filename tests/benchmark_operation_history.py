"""Rendimiento reproducible con bases temporales; nunca abre datos de producción.

python -B -m tests.benchmark_operation_history --output resultado.json
--baseline RUTA lee solamente los dos repositorios de operaciones anteriores.
"""

import argparse
from dataclasses import replace
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import patch

import database
from history_models import Actor, HistoryEvent, OperationContext
from models import Assignment, EstadoActivo, EstadoAsignacion, Loan
from repositories.sqlite_assignment_repository import SqliteAssignmentRepository
from repositories.sqlite_loan_repository import SqliteLoanRepository
from services.asset_history_service import initialize_asset_history, asset_history_transaction
from services.history_service import HistoryWriter
from services.operation_history_service import initialize_operation_history
from tests.benchmark_asset_history import load_class, summary


def prepare_assets():
    database.initialize_database()
    with database.get_connection() as db:
        db.executemany("""INSERT INTO assets(codigo,categoria,descripcion,cantidad,unidad,estado,
            disponibilidad,fecha_registro) VALUES (?,'Periféricos','QA sintético',1,'Unidad',
            'Operativo','Disponible','2026-01-01')""", [(f'TIC-PER-{n:03d}',) for n in range(1, 4)])
    initialize_asset_history()
    initialize_operation_history()


def fill_history(count):
    actor = Actor('windows', 'qa\\benchmark', 'QA\\Benchmark', 'test')
    writer = HistoryWriter()
    with asset_history_transaction() as db:
        for sequence in range(count):
            before = dict(db.execute('SELECT * FROM assets WHERE id=3').fetchone())
            db.execute('UPDATE assets SET observaciones=? WHERE id=3', (f'QA {sequence}',))
            after = dict(db.execute('SELECT * FROM assets WHERE id=3').fetchone())
            writer.append(db, OperationContext.create(actor, 'asset.edit', {'sequence': sequence}),
                          [HistoryEvent('asset.edited', 'asset', 3, before['codigo'], after, before)])


def integrity():
    with database.get_connection() as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        return db.execute('SELECT COUNT(*) FROM history_events').fetchone()[0]


def run(baseline=None, samples=30):
    versions = [('integrated', SqliteAssignmentRepository, SqliteLoanRepository)]
    if baseline:
        versions.insert(0, ('previous',
            load_class(baseline/'repositories/sqlite_assignment_repository.py', 'qa_prior_assignment', 'SqliteAssignmentRepository'),
            load_class(baseline/'repositories/sqlite_loan_repository.py', 'qa_prior_loan', 'SqliteLoanRepository')))
    results = []
    today = date.today().isoformat()
    future = (date.today()+timedelta(days=10)).isoformat()
    with tempfile.TemporaryDirectory(prefix='operation_history_benchmark_') as directory:
        for label, assignment_class, loan_class in versions:
            with patch.object(database, 'DATABASE_PATH', Path(directory)/f'{label}.db'):
                prepare_assets()
                assignments, loans = assignment_class(), loan_class()
                for target in (0, 10000):
                    if target:
                        fill_history(target)
                    times = {case: [] for case in ('assignment_create', 'assignment_close', 'loan_create',
                        'loan_edit', 'loan_return', 'assignment_refresh', 'loan_refresh', 'startup_repeat')}
                    for sample in range(samples+2):
                        def measure(case, callback):
                            started = time.perf_counter()
                            result = callback()
                            if sample >= 2:
                                times[case].append((time.perf_counter()-started)*1000)
                            return result
                        assignment = measure('assignment_create', lambda: assignments.crear(Assignment(1, 'QA', cantidad=1)))
                        measure('assignment_close', lambda: assignments.actualizar(replace(assignment,
                            estado=EstadoAsignacion.DEVUELTA, fecha_cierre=today)))
                        loan = measure('loan_create', lambda: loans.crear(Loan(2, 'Recibe QA', 'Entrega QA', 1,
                            EstadoActivo.OPERATIVO, today, future)))
                        measure('loan_edit', lambda: loans.actualizar(replace(loan, observaciones='QA medición',
                            motivo_edicion='Medición sintética')))
                        measure('loan_return', lambda: loans.devolver(loan.id, 'Operativo', ''))
                        measure('assignment_refresh', assignments.listar)
                        measure('loan_refresh', loans.listar)
                        # No contar la captura pendiente de la versión sin integración como arranque habitual.
                        initialize_operation_history()
                        measure('startup_repeat', initialize_operation_history)
                    record = dict(version=label, seeded_events=target, actual_events=integrity(),
                        measurements={case: summary(values) for case, values in times.items()})
                    results.append(record)
                    print(json.dumps(record), flush=True)
        for size in (10, 500, 2000):
            with patch.object(database, 'DATABASE_PATH', Path(directory)/f'overdue_{size}.db'):
                prepare_assets()
                yesterday = (date.today()-timedelta(days=1)).isoformat()
                with database.get_connection() as db:
                    db.execute("UPDATE assets SET cantidad=?,disponibilidad_previa='Disponible',disponibilidad='En préstamo' WHERE id=2", (size,))
                    db.executemany("""INSERT INTO loans(codigo,asset_id,responsable,persona_entrega,cantidad,
                        estado_equipo_salida,fecha_prestamo,fecha_vencimiento,estado)
                        VALUES (?,2,'Recibe QA','Entrega QA',1,'Operativo',?,?,'Activo')""",
                        [(f'PRE-{n:06d}', yesterday, yesterday) for n in range(1, size+1)])
                started = time.perf_counter()
                initialize_operation_history()
                activation_ms = (time.perf_counter()-started)*1000
                loans = SqliteLoanRepository()
                started = time.perf_counter()
                rows = loans.listar()
                expiry_ms = (time.perf_counter()-started)*1000
                assert len(rows) == size and all(row.estado == 'Vencido' for row in rows)
                repeated = []
                for _ in range(samples):
                    started = time.perf_counter()
                    loans.listar()
                    repeated.append((time.perf_counter()-started)*1000)
                with database.get_connection() as db:
                    assert db.execute("SELECT COUNT(*) FROM history_events WHERE event_type='loan.overdue'").fetchone()[0] == size
                record = dict(case='overdue_volume', loans=size, first_activation_ms=round(activation_ms, 3),
                    expiry_ms=round(expiry_ms, 3), repeat_refresh=summary(repeated), actual_events=integrity())
                results.append(record)
                print(json.dumps(record), flush=True)
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(run(args.baseline), indent=2), encoding='utf-8')
