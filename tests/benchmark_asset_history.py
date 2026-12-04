"""Mediciones reproducibles sobre datos sintéticos. No abre la base de producción.

python -B -m tests.benchmark_asset_history --output resultado.json
Opcional: --baseline RUTA_CODIGO_ANTERIOR (solo lee sus dos archivos de Activos).
"""

import argparse
from contextlib import contextmanager
from dataclasses import replace
import importlib.util
import json
import math
from pathlib import Path
import statistics
import tempfile
import time
from unittest.mock import patch

import database
from history_models import Actor, HistoryEvent, OperationContext
from models import Asset, Assignment, CategoriaActivo
from repositories.sqlite_asset_repository import SQLiteAssetRepository
from repositories.sqlite_assignment_repository import SqliteAssignmentRepository
from services.asset_actions import AssetActions
from services.asset_history_service import initialize_asset_history, asset_history_transaction
from services.history_service import HistoryWriter


def summary(values):
    ordered = sorted(values)
    return dict(samples=len(values), median_ms=round(statistics.median(values), 3),
                p95_ms=round(ordered[math.ceil(len(values)*.95)-1], 3), max_ms=round(max(values), 3))


def load_class(path, name, class_name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, class_name)


def run(baseline=None, samples=30):
    versions = [('integrated', SQLiteAssetRepository, AssetActions)]
    if baseline:
        versions.insert(0, ('previous',
            load_class(baseline/'repositories/sqlite_asset_repository.py', 'qa_old_repo', 'SQLiteAssetRepository'),
            load_class(baseline/'services/asset_actions.py', 'qa_old_actions', 'AssetActions')))
    results = []
    with tempfile.TemporaryDirectory(prefix='asset_history_benchmark_') as directory:
        for label, repository_class, actions_class in versions:
            path = Path(directory)/f'{label}.db'
            with patch.object(database, 'DATABASE_PATH', path):
                database.initialize_database()
                with database.get_connection() as db:
                    db.executemany("""INSERT INTO assets(codigo,categoria,descripcion,cantidad,unidad,estado,disponibilidad,fecha_registro)
                        VALUES (?,'Periféricos','Sintético QA',2000,'Unidad','Operativo','Disponible','2026-01-01')""",
                        [(f'TIC-PER-{i:03d}',) for i in range(1, 166)])
                started = time.perf_counter()
                captured = initialize_asset_history()
                first_start_ms = (time.perf_counter()-started)*1000
                repo, actions = repository_class(), actions_class()
                writer = HistoryWriter()
                actor = Actor('windows', 'qa\\benchmark', 'QA\\Benchmark', 'test')
                for target in (0, 10000):
                    if target:
                        with asset_history_transaction() as db:
                            for index in range(target):
                                before = dict(db.execute('SELECT * FROM assets WHERE id=1').fetchone())
                                db.execute('UPDATE assets SET observaciones=? WHERE id=1', (f'Volumen QA {index}',))
                                after = dict(db.execute('SELECT * FROM assets WHERE id=1').fetchone())
                                context = OperationContext.create(actor, 'asset.edit', {'sequence': index})
                                writer.append(db, context, [HistoryEvent('asset.edited', 'asset', 1, before['codigo'], after, before)])
                    times = {case: [] for case in ('create', 'edit', 'partial_retirement', 'total_with_two_assignments', 'startup_repeat')}
                    for sample in range(samples+2):
                        def measure(case, callback):
                            start = time.perf_counter()
                            result = callback()
                            if sample >= 2:
                                times[case].append((time.perf_counter()-start)*1000)
                            return result
                        measure('create', lambda: repo.crear(Asset(CategoriaActivo.PERIFERICOS, 'Alta QA', cantidad=5)))
                        asset = repo.obtener_por_id(2)
                        original = actions.consultar(asset.id)
                        measure('edit', lambda: actions.editar(asset, original, f'Editado {target}-{sample}', '', '', '',
                                                               'Operativo', '', 'Medición QA'))
                        asset = repo.obtener_por_id(3)
                        original = actions.consultar(asset.id)
                        measure('partial_retirement', lambda: actions.retirar(asset, original, 'Otra', 'Medición QA', '1'))
                        asset = repo.crear(Asset(CategoriaActivo.PERIFERICOS, 'Baja total QA', cantidad=5))
                        assignment_repo = SqliteAssignmentRepository()
                        for quantity in (2, 3):
                            assignment_repo.crear(Assignment(asset.id, 'Responsable QA', cantidad=quantity))
                        original = actions.consultar(asset.id)
                        measure('total_with_two_assignments', lambda: actions.retirar(asset, original, 'Otra', 'Medición QA', '5'))
                        # En la versión anterior las altas no se auditan: no medir aquí su
                        # captura inicial como si fuera un arranque normal sin pendientes.
                        initialize_asset_history()
                        measure('startup_repeat', initialize_asset_history)
                    with database.get_connection() as db:
                        count = db.execute('SELECT COUNT(*) FROM history_events').fetchone()[0]
                        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
                        assert not db.execute('PRAGMA foreign_key_check').fetchall()
                    record = dict(version=label, seeded_events=target, actual_events=count,
                                  initial_assets=captured, first_activation_ms=round(first_start_ms, 3),
                                  measurements={case: summary(values) for case, values in times.items()})
                    results.append(record)
                    print(json.dumps(record), flush=True)
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(run(args.baseline), indent=2), encoding='utf-8')
