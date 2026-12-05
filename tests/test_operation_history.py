"""Asignaciones y Préstamos con Historial: pruebas sintéticas, nunca datos reales."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import database
from controllers.assignment_controller import AssignmentController
from controllers.loan_controller import LoanController
from history_errors import HistoryBusyError, HistoryConflictError, HistoryStorageError, HistoryValidationError
from history_models import Actor
from models import Asset, Assignment, CategoriaActivo, DisponibilidadActivo, EstadoActivo, EstadoAsignacion, Loan
from repositories.sqlite_asset_repository import SQLiteAssetRepository
from repositories.sqlite_assignment_repository import SqliteAssignmentRepository
from repositories.sqlite_loan_repository import SqliteLoanRepository
from services.asset_history_service import AssetHistoryService, initialize_asset_history
from services.operation_history_service import OperationHistoryService, initialize_operation_history
from services.history_service import HistoryWriter
from services.notification_service import NotificationService


class QAActor:
    def current(self):
        return Actor('windows', 'qa\\operador', 'QA\\Operador', 'test')


class OperationFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='operation_history_')
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'qa.db'
        patcher = patch.object(database, 'DATABASE_PATH', self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        database.initialize_database()
        initialize_asset_history()
        initialize_operation_history()
        self.history = OperationHistoryService(actor_provider=QAActor())
        self.assets = SQLiteAssetRepository(AssetHistoryService(actor_provider=QAActor()))
        self.assignments = SqliteAssignmentRepository(self.history)
        self.loans = SqliteLoanRepository(self.history)
        self.assignment_controller = AssignmentController(self.assignments, self.assets)
        self.loan_controller = LoanController(self.loans, self.assets)

    def asset(self, quantity=5, availability='Disponible', condition='Operativo'):
        return self.assets.crear(Asset(CategoriaActivo.PERIFERICOS, 'Equipo QA', cantidad=quantity,
            disponibilidad=DisponibilidadActivo(availability), estado=EstadoActivo(condition)))

    def assignment(self, asset, quantity=2, **kwargs):
        return Assignment(asset.id, 'Responsable QA', cantidad=quantity, **kwargs)

    def loan(self, asset, quantity=2, due=None, **kwargs):
        due = due or date.today().isoformat()
        return Loan(asset.id, 'Recibe QA', 'Entrega QA', quantity, EstadoActivo.OPERATIVO,
                    min(date.today().isoformat(), due), due, **kwargs)

    def rows(self, sql, params=()):
        with database.get_connection() as db:
            return [dict(row) for row in db.execute(sql, params)]

    def state(self):
        return {table: self.rows(f'SELECT * FROM {table} ORDER BY 1') for table in
                ('assets','assignments','loans','history_operations','history_events')}

    def events(self, event_type=None):
        sql = '''SELECT e.*,o.origin,o.actor_kind,o.correlation_id FROM history_events e
            JOIN history_operations o USING(operation_id)'''
        return self.rows(sql + (' WHERE event_type=?' if event_type else '') + ' ORDER BY event_id',
                         (event_type,) if event_type else ())

    def trigger(self, condition):
        with database.get_connection() as db:
            db.execute(f"""CREATE TRIGGER qa_fail BEFORE INSERT ON history_events WHEN {condition}
                           BEGIN SELECT RAISE(ABORT,'Fallo QA'); END""")

    def drop_trigger(self):
        with database.get_connection() as db:
            db.execute('DROP TRIGGER qa_fail')

    def assert_integrity(self):
        with database.get_connection() as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])


class AssignmentHistoryTests(OperationFixture):
    def test_partial_assignment_records_operation_without_inventing_asset_changes(self):
        asset = self.asset()
        item = self.assignments.crear(self.assignment(asset))
        events = self.events('assignment.created')
        self.assertEqual(len(events), 1)
        self.assertEqual(json.loads(events[0]['after_json'])['id'], item.id)
        self.assertEqual(events[0]['quantity_delta'], 0)
        self.assertEqual(self.events('asset.updated_by_assignment'), [])
        self.assertEqual(self.assets.obtener_por_id(asset.id).cantidad, 5)
        self.assert_integrity()

    def test_full_assignment_records_trigger_effect_in_same_operation(self):
        asset = self.asset(availability='En bodega')
        self.assignments.crear(self.assignment(asset, 5))
        principal = self.events('assignment.created')[0]
        affected = self.events('asset.updated_by_assignment')[0]
        self.assertEqual(principal['operation_id'], affected['operation_id'])
        self.assertEqual(principal['correlation_id'], affected['correlation_id'])
        self.assertEqual(json.loads(affected['before_json'])['disponibilidad'], 'En bodega')
        self.assertEqual(json.loads(affected['after_json'])['disponibilidad'], 'Asignado')
        self.assertEqual(affected['quantity_delta'], 0)

    def test_return_and_cancel_restore_availability_with_different_event_types(self):
        for state, expected in ((EstadoAsignacion.DEVUELTA, 'assignment.returned'),
                                (EstadoAsignacion.CANCELADA, 'assignment.cancelled')):
            with self.subTest(state=state):
                asset = self.asset(availability='En bodega')
                item = self.assignments.crear(self.assignment(asset, 5))
                closed = self.assignment_controller.cerrar(item.id, state)
                event = self.events(expected)[-1]
                self.assertEqual(json.loads(event['before_json'])['estado'], 'Activa')
                self.assertEqual(json.loads(event['after_json'])['estado'], state)
                self.assertEqual(closed.fecha_cierre, event['effective_on'])
                self.assertEqual(self.assets.obtener_por_id(asset.id).disponibilidad, 'En bodega')
                self.assertEqual(self.assets.obtener_por_id(asset.id).cantidad, 5)

    def test_create_same_token_is_exactly_once(self):
        asset = self.asset()
        token = str(uuid4())
        first = self.assignments.crear(self.assignment(asset), operation_id=token)
        before = self.state()
        second = self.assignments.crear(self.assignment(asset), operation_id=token)
        self.assertEqual(first, second)
        self.assertEqual(before, self.state())

    def test_close_retry_through_controller_is_exactly_once(self):
        item = self.assignments.crear(self.assignment(self.asset(), 5))
        token = str(uuid4())
        first = self.assignment_controller.cerrar(item.id, 'Devuelta', operation_id=token)
        before = self.state()
        second = self.assignment_controller.cerrar(item.id, 'Devuelta', operation_id=token)
        self.assertEqual(first, second)
        self.assertEqual(before, self.state())
        with self.assertRaises(ValueError):
            self.assignment_controller.cerrar(item.id, 'Devuelta')
        self.assertEqual(before, self.state())

    def test_same_token_changed_create_or_close_command_is_rejected(self):
        asset = self.asset()
        token = str(uuid4())
        item = self.assignments.crear(self.assignment(asset), operation_id=token)
        before = self.state()
        with self.assertRaises(HistoryConflictError):
            self.assignments.crear(self.assignment(asset, 3), operation_id=token)
        self.assertEqual(before, self.state())
        close_token = str(uuid4())
        self.assignment_controller.cerrar(item.id, 'Devuelta', operation_id=close_token)
        before = self.state()
        with self.assertRaises(HistoryConflictError):
            self.assignment_controller.cerrar(item.id, 'Cancelada', operation_id=close_token)
        self.assertEqual(before, self.state())

    def test_second_event_failure_rolls_back_assignment_and_asset_trigger(self):
        asset = self.asset()
        self.trigger("NEW.event_type='asset.updated_by_assignment'")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.assignments.crear(self.assignment(asset, 5))
        self.assertEqual(before, self.state())

    def test_failed_closure_rolls_back_availability_and_header(self):
        item = self.assignments.crear(self.assignment(self.asset(), 5))
        self.trigger("NEW.event_type='asset.updated_by_assignment'")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.assignment_controller.cerrar(item.id, 'Cancelada')
        self.assertEqual(before, self.state())

    def test_invalid_stock_or_missing_asset_does_not_write_history(self):
        asset = self.asset()
        before = self.state()
        for candidate in (self.assignment(asset, 6), replace(self.assignment(asset), asset_id=9999)):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                self.assignments.crear(candidate)
        self.assertEqual(before, self.state())

    def test_concurrent_same_token_does_not_duplicate_assignments(self):
        asset = self.asset()
        token = str(uuid4())
        barrier = threading.Barrier(2)
        def worker(_):
            barrier.wait()
            return self.assignments.crear(self.assignment(asset), operation_id=token)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(worker, range(2)))
        self.assertEqual(first, second)
        self.assertEqual(len(self.events('assignment.created')), 1)

    def test_refresh_is_readonly_and_never_duplicates_events(self):
        item = self.assignments.crear(self.assignment(self.asset()))
        before = self.state()
        for _ in range(3):
            self.assignments.listar()
            self.assignments.obtener_por_id(item.id)
            self.assignments.obtener_por_codigo(item.codigo)
        self.assertEqual(before, self.state())


class LoanHistoryTests(OperationFixture):
    def test_create_records_reservation_and_does_not_decrease_quantity(self):
        asset = self.asset(availability='En bodega')
        item = self.loans.crear(self.loan(asset))
        event = self.events('loan.created')[0]
        affected = self.events('asset.updated_by_loan')[0]
        self.assertEqual(event['operation_id'], affected['operation_id'])
        self.assertEqual(json.loads(event['after_json'])['id'], item.id)
        self.assertEqual(json.loads(affected['before_json'])['disponibilidad'], 'En bodega')
        self.assertEqual(json.loads(affected['after_json'])['disponibilidad'], 'En préstamo')
        self.assertEqual(affected['quantity_delta'], 0)
        self.assertEqual(self.assets.obtener_por_id(asset.id).cantidad, 5)
        self.assert_integrity()

    def test_create_retry_and_conflicting_content(self):
        asset = self.asset()
        token = str(uuid4())
        first = self.loans.crear(self.loan(asset), operation_id=token)
        before = self.state()
        self.assertEqual(first, self.loans.crear(self.loan(asset), operation_id=token))
        with self.assertRaises(HistoryConflictError):
            self.loans.crear(self.loan(asset, 3), operation_id=token)
        self.assertEqual(before, self.state())

    def test_second_loan_same_asset_does_not_invent_asset_event(self):
        asset = self.asset()
        self.loans.crear(self.loan(asset, 1))
        self.loans.crear(self.loan(asset, 1))
        self.assertEqual(len(self.events('loan.created')), 2)
        self.assertEqual(len(self.events('asset.updated_by_loan')), 1)

    def test_edit_extension_and_repeat_through_controller(self):
        item = self.loans.crear(self.loan(self.asset()))
        future = (date.today()+timedelta(days=7)).isoformat()
        token = str(uuid4())
        args = (item.id, 'Nueva persona', 'Entrega QA', future, 'Notas', 'Prórroga')
        first = self.loan_controller.editar(*args, operation_id=token)
        before = self.state()
        self.assertEqual(first, self.loan_controller.editar(*args, operation_id=token))
        self.assertEqual(before, self.state())
        event = self.events('loan.edited')[0]
        self.assertEqual(json.loads(event['before_json'])['fecha_vencimiento'], item.fecha_vencimiento)
        self.assertEqual(json.loads(event['after_json'])['fecha_vencimiento'], future)
        self.assertEqual(event['reason_text'], 'Prórroga')
        self.assertEqual(len(self.events('asset.updated_by_loan')), 1)

    def test_same_edit_without_changes_does_not_generate_event(self):
        item = self.loans.crear(self.loan(self.asset()))
        changed = replace(item, motivo_edicion='QA')
        self.loans.actualizar(changed)
        before = self.state()
        self.loans.actualizar(changed)
        self.assertEqual(before, self.state())

    def test_edit_to_another_asset_audits_both_inventory_effects(self):
        first, second = self.asset(), self.asset(availability='En bodega')
        item = self.loans.crear(self.loan(first))
        changed = self.loans.actualizar(replace(item, asset_id=second.id, motivo_edicion='Sustitución QA'))
        event = self.events('loan.edited')[0]
        same_operation = [e for e in self.events() if e['operation_id']==event['operation_id']]
        self.assertEqual(len(same_operation), 3)
        self.assertEqual(json.loads(event['before_json'])['asset_id'], first.id)
        self.assertEqual(json.loads(event['after_json'])['asset_id'], second.id)
        self.assertEqual(changed.asset_id, second.id)
        self.assertEqual(self.assets.obtener_por_id(first.id).disponibilidad, 'Disponible')
        self.assertEqual(self.assets.obtener_por_id(second.id).disponibilidad, 'En préstamo')
        self.assert_integrity()

    def test_return_retry_does_not_append_notes_or_events_again(self):
        asset = self.asset(availability='En bodega')
        item = self.loans.crear(self.loan(asset))
        token = str(uuid4())
        first = self.loan_controller.devolver(item.id, 'Regular', 'Golpe registrado', operation_id=token)
        before = self.state()
        second = self.loan_controller.devolver(item.id, 'Regular', 'Golpe registrado', operation_id=token)
        self.assertEqual(first, second)
        self.assertEqual(before, self.state())
        event = self.events('loan.returned')[0]
        self.assertEqual(json.loads(event['after_json'])['estado'], 'Entregado')
        self.assertEqual(json.loads(event['after_json'])['estado_equipo_retorno'], 'Regular')
        self.assertEqual(self.assets.obtener_por_id(asset.id).disponibilidad, 'En bodega')
        self.assertEqual(self.assets.obtener_por_id(asset.id).cantidad, 5)

    def test_return_with_another_loan_keeps_reserved_state(self):
        asset = self.asset()
        first = self.loans.crear(self.loan(asset, 1))
        second = self.loans.crear(self.loan(asset, 1))
        self.loans.devolver(first.id, 'Regular', 'QA')
        self.assertEqual(self.assets.obtener_por_id(asset.id).disponibilidad, 'En préstamo')
        event = self.events('asset.updated_by_loan')[-1]
        self.assertEqual(json.loads(event['after_json'])['estado'], 'Regular')
        self.loans.devolver(second.id, 'Operativo', '')
        self.assertEqual(self.assets.obtener_por_id(asset.id).disponibilidad, 'Disponible')

    def test_create_edit_and_return_audit_failures_are_atomic(self):
        asset = self.asset()
        self.trigger("NEW.event_type='asset.updated_by_loan'")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.loans.crear(self.loan(asset))
        self.assertEqual(before, self.state())
        self.drop_trigger()
        item = self.loans.crear(self.loan(asset))
        self.trigger("NEW.event_type IN ('loan.edited','asset.updated_by_loan')")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.loans.actualizar(replace(item, responsable='Cambio QA', motivo_edicion='QA'))
        self.assertEqual(before, self.state())
        with self.assertRaises(HistoryStorageError):
            self.loans.devolver(item.id, 'Operativo', '')
        self.assertEqual(before, self.state())

    def test_assigned_maintenance_retired_and_unverified_assets_remain_blocked(self):
        for availability, condition in [('Asignado','Operativo'),('En reparación','Operativo'),
                                         ('Disponible','En mantenimiento'),
                                         ('Dado de baja','Operativo'),('Disponible','No verificado')]:
            with self.subTest(availability=availability, condition=condition):
                asset = self.asset(availability=availability, condition=condition)
                before = self.state()
                with self.assertRaises(ValueError):
                    self.loans.crear(self.loan(asset))
                self.assertEqual(before, self.state())

    def test_regular_still_requires_confirmation_in_controller(self):
        asset = self.asset(condition='Regular')
        today = date.today().isoformat()
        args = (asset.id, 'Persona QA', 'Entrega QA', '1', 'Regular', today, today, '')
        before = self.state()
        with self.assertRaisesRegex(ValueError, 'Confirma'):
            self.loan_controller.registrar(*args)
        self.assertEqual(before, self.state())
        self.loan_controller.registrar(*args, aceptar_regular=True)
        self.assertEqual(len(self.events('loan.created')), 1)

    def test_missing_reason_and_overstock_leave_no_events(self):
        asset = self.asset()
        before = self.state()
        with self.assertRaises(ValueError):
            self.loans.crear(self.loan(asset, 6))
        self.assertEqual(before, self.state())
        item = self.loans.crear(self.loan(asset))
        before = self.state()
        with self.assertRaises(ValueError):
            self.loans.actualizar(replace(item, responsable='Otra'))
        self.assertEqual(before, self.state())

    def test_concurrent_create_with_same_token_is_exactly_once(self):
        asset = self.asset()
        token = str(uuid4())
        barrier = threading.Barrier(2)
        def worker(_):
            barrier.wait()
            return self.loans.crear(self.loan(asset), operation_id=token)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(worker, range(2)))
        self.assertEqual(first, second)
        self.assertEqual(len(self.events('loan.created')), 1)


class OverdueHistoryTests(OperationFixture):
    def overdue(self):
        yesterday = (date.today()-timedelta(days=1)).isoformat()
        return self.loans.crear(self.loan(self.asset(), due=yesterday))

    def test_today_is_active_and_next_day_is_overdue_with_effective_date(self):
        item = self.loans.crear(self.loan(self.asset()))
        before = self.state()
        self.assertEqual(self.loans.obtener_por_id(item.id).estado, 'Activo')
        self.assertEqual(before, self.state())
        tomorrow = date.today()+timedelta(days=1)
        with patch('repositories.sqlite_loan_repository.date') as clock:
            clock.today.return_value = tomorrow
            self.assertEqual(self.loans.obtener_por_id(item.id).estado, 'Vencido')
        event = self.events('loan.overdue')[0]
        self.assertEqual(event['effective_on'], tomorrow.isoformat())
        self.assertEqual(event['actor_kind'], 'system')
        self.assertEqual(event['origin'], 'automatic')
        self.assertEqual(json.loads(event['before_json'])['estado'], 'Activo')
        self.assertEqual(json.loads(event['after_json'])['estado'], 'Vencido')

    def test_repeated_refresh_and_notifications_do_not_duplicate_overdue(self):
        item = self.overdue()
        notifications = NotificationService(self.loans)
        for _ in range(4):
            self.loans.listar()
            self.loans.obtener_por_id(item.id)
            self.assertEqual(len(notifications.pending()), 1)
        self.assertEqual(len(self.events('loan.overdue')), 1)
        self.loans.devolver(item.id, 'Operativo', '')
        self.assertEqual(notifications.pending(), [])
        self.assertEqual(len(self.events('loan.overdue')), 1)
        self.assert_integrity()

    def test_failed_overdue_event_rolls_back_state_and_retry_recovers(self):
        item = self.overdue()
        self.trigger("NEW.event_type='loan.overdue'")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.loans.listar()
        self.assertEqual(before, self.state())
        self.drop_trigger()
        self.assertEqual(self.loans.obtener_por_id(item.id).estado, 'Vencido')
        self.assertEqual(len(self.events('loan.overdue')), 1)

    def test_failed_return_rolls_back_its_prior_overdue_transition_too(self):
        item = self.overdue()
        self.trigger("NEW.event_type='loan.returned'")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.loans.devolver(item.id, 'Operativo', '')
        self.assertEqual(before, self.state())
        self.drop_trigger()
        self.loans.devolver(item.id, 'Operativo', '')
        self.assertEqual(len(self.events('loan.overdue')), 1)
        self.assertEqual(len(self.events('loan.returned')), 1)

    def test_extension_reactivates_then_new_deadline_can_expire_once(self):
        item = self.overdue()
        self.loans.listar()
        tomorrow = date.today()+timedelta(days=1)
        self.loan_controller.editar(item.id, item.responsable, item.persona_entrega,
                                    tomorrow.isoformat(), '', 'Prórroga QA')
        self.assertEqual(self.loans.obtener_por_id(item.id).estado, 'Activo')
        with patch('repositories.sqlite_loan_repository.date') as clock:
            clock.today.return_value = tomorrow+timedelta(days=1)
            self.loans.listar()
            self.loans.listar()
        events = self.events('loan.overdue')
        self.assertEqual(len(events), 2)
        self.assertEqual(len({e['operation_id'] for e in events}), 2)
        self.assertEqual(events[-1]['effective_on'], (tomorrow+timedelta(days=1)).isoformat())

    def test_concurrent_refresh_only_records_one_transition(self):
        self.overdue()
        barrier = threading.Barrier(2)
        def worker(_):
            barrier.wait()
            return self.loans.listar()[0].estado
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(worker, range(2))), ['Vencido','Vencido'])
        self.assertEqual(len(self.events('loan.overdue')), 1)

    def test_read_without_pending_expirations_does_not_require_writer_lock(self):
        item = self.loans.crear(self.loan(self.asset()))
        before = self.state()
        with database.get_connection() as writer:
            writer.execute('BEGIN IMMEDIATE')
            self.assertEqual(self.loans.obtener_por_id(item.id).estado, 'Activo')
            self.assertEqual(len(self.loans.listar()), 1)
        self.assertEqual(before, self.state())

    def test_more_than_one_batch_expires_all_once(self):
        asset = self.asset(quantity=600)
        yesterday = (date.today()-timedelta(days=1)).isoformat()
        # Datos heredados sintéticos para medir el procesamiento por lotes.
        with database.get_connection() as db:
            db.executemany('''INSERT INTO loans(codigo,asset_id,responsable,persona_entrega,cantidad,
                estado_equipo_salida,fecha_prestamo,fecha_vencimiento,estado)
                VALUES (?,?,'QA','QA',1,'Operativo',?,?,'Activo')''',
                [(f'QA-LOAN-{i}',asset.id,yesterday,yesterday) for i in range(505)])
        self.loans.listar()
        before = self.state()
        self.loans.listar()
        self.assertEqual(before, self.state())
        self.assertEqual(len(self.events('loan.overdue')), 505)
        self.assertEqual(len({e['loan_id'] for e in self.events('loan.overdue')}), 505)


class OperationSafetyTests(OperationFixture):
    def test_sql_input_stays_data_and_invalid_token_does_not_write(self):
        asset = self.asset()
        text = "QA ñ '); DROP TABLE loans; --"
        item = self.assignments.crear(replace(self.assignment(asset), responsable=text))
        self.assertEqual(json.loads(self.events('assignment.created')[0]['after_json'])['responsable'], text)
        self.assignment_controller.cerrar(item.id, 'Devuelta')
        loan = self.loans.crear(replace(self.loan(asset), observaciones=text))
        self.loans.devolver(loan.id, 'Operativo', text)
        before = self.state()
        with self.assertRaises(HistoryValidationError):
            self.assignments.crear(self.assignment(asset), operation_id="'; DROP TABLE assets; --")
        self.assertEqual(before, self.state())
        self.assert_integrity()

    def test_busy_database_is_bounded_and_has_no_partial_changes(self):
        asset = self.asset()
        before = self.state()
        with database.get_connection() as blocker:
            blocker.execute('BEGIN IMMEDIATE')
            started = time.perf_counter()
            with self.assertRaises(HistoryBusyError):
                self.assignments.crear(self.assignment(asset))
            self.assertLess(time.perf_counter()-started, 1.5)
            with self.assertRaises(HistoryBusyError):
                self.loans.crear(self.loan(asset))
        self.assertEqual(before, self.state())

    def test_real_commit_failure_reverts_operation_asset_and_events(self):
        asset = self.asset()
        with database.get_connection() as db:
            db.execute('CREATE TABLE qa_commit (asset_id INTEGER REFERENCES assets(id) DEFERRABLE INITIALLY DEFERRED)')
        class CommitFailure(HistoryWriter):
            def append(self, db, context, events):
                result = super().append(db, context, events)
                db.execute('INSERT INTO qa_commit VALUES (999999)')
                return result
        service = OperationHistoryService(CommitFailure(), QAActor())
        for operation in (lambda: SqliteAssignmentRepository(service).crear(self.assignment(asset, 5)),
                          lambda: SqliteLoanRepository(service).crear(self.loan(asset))):
            before = self.state()
            with self.assertRaises(HistoryStorageError):
                operation()
            self.assertEqual(before, self.state())
            self.assertEqual(self.rows('SELECT * FROM qa_commit'), [])

    def test_missing_operator_prevents_any_write(self):
        asset = self.asset()
        before = self.state()
        with patch.object(self.history.assets.actor_provider, 'current', side_effect=HistoryValidationError('Cuenta no disponible')):
            with self.assertRaises(HistoryValidationError):
                self.assignments.crear(self.assignment(asset))
            with self.assertRaises(HistoryValidationError):
                self.loans.crear(self.loan(asset))
        self.assertEqual(before, self.state())

    def test_baseline_is_idempotent_and_leaves_all_business_rows_unchanged(self):
        asset = self.asset()
        yesterday = (date.today()-timedelta(days=1)).isoformat()
        with database.get_connection() as db:
            db.execute("""INSERT INTO assignments(codigo,asset_id,responsable,cantidad,fecha_asignacion,estado)
                VALUES ('QA-OLD-ASG',?,'QA',1,?,'Activa')""", (asset.id,yesterday))
            db.execute("""INSERT INTO loans(codigo,asset_id,responsable,persona_entrega,cantidad,estado_equipo_salida,
                fecha_prestamo,fecha_vencimiento,estado) VALUES ('QA-OLD-LOAN',?,'QA','QA',1,'Operativo',?,?,'Activo')""",
                (asset.id,yesterday,yesterday))
        before = self.state()
        self.assertEqual(initialize_operation_history(), {'assignment': 1,'loan': 1})
        after = self.state()
        for table in ('assets','assignments','loans'):
            self.assertEqual(before[table], after[table])
        events = self.events('entity.initial_snapshot')
        self.assertEqual(len(events), 2)
        self.assertTrue(all(e['effective_on'] is None and e['before_json'] is None and e['quantity_delta']==0 for e in events))
        self.assertEqual(initialize_operation_history(), {'assignment': 0,'loan': 0})
        self.assertEqual(after, self.state())

    def test_baseline_failure_reverts_both_entity_types(self):
        asset = self.asset()
        today = date.today().isoformat()
        with database.get_connection() as db:
            db.execute("""INSERT INTO assignments(codigo,asset_id,responsable,cantidad,fecha_asignacion,estado)
                VALUES ('QA-ASG',?,'QA',1,?,'Activa')""", (asset.id,today))
            db.execute("""INSERT INTO loans(codigo,asset_id,responsable,persona_entrega,cantidad,estado_equipo_salida,
                fecha_prestamo,fecha_vencimiento,estado) VALUES ('QA-LOAN',?,'QA','QA',1,'Operativo',?,?,'Activo')""",
                (asset.id,today,today))
        self.trigger("NEW.entity_kind='loan'")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            initialize_operation_history()
        self.assertEqual(before, self.state())


class OperationViewTests(OperationFixture):
    """Controles y callbacks reales con una página simulada, sin ventana Windows."""
    def page(self):
        from tests.test_asset_history import FakePage
        return FakePage()

    def test_assignment_form_uncertain_response_retries_without_duplicate(self):
        from views.assignment_view import AssignmentView
        asset = self.asset()
        view = AssignmentView(self.page(), self.assignment_controller)
        view._recargar()
        view.activo.value = str(asset.id)
        view.responsable.value = 'Persona QA'
        view.cantidad.value = '2'
        original = self.assignment_controller.registrar
        first = True
        def uncertain(**kwargs):
            nonlocal first
            result = original(**kwargs)
            if first:
                first = False
                raise RuntimeError('Respuesta perdida después de confirmar: QA')
            return result
        with patch.object(self.assignment_controller, 'registrar', side_effect=uncertain):
            with self.assertLogs(level='ERROR'):
                asyncio.run(view._guardar(None))
            self.assertEqual(view.activo.value, str(asset.id))
            asyncio.run(view._guardar(None))
        self.assertIsNone(view.activo.value)
        self.assertEqual(view.responsable.value, '')
        self.assertEqual(len(self.assignments.listar()), 1)
        self.assertEqual(len(self.events('assignment.created')), 1)
        self.assertEqual(len(view.tabla.rows), 1)

    def test_assignment_failed_close_keeps_confirmation_and_can_retry(self):
        from views.assignment_view import AssignmentView
        item = self.assignments.crear(self.assignment(self.asset(), 5))
        view = AssignmentView(self.page(), self.assignment_controller)
        view._recargar()
        asyncio.run(view._pedir_cierre(SimpleNamespace(control=SimpleNamespace(data=(item.id, EstadoAsignacion.DEVUELTA)))))
        self.trigger("NEW.event_type='assignment.returned'")
        with self.assertLogs(level='ERROR'):
            asyncio.run(view._confirmar(None))
        self.assertIsNotNone(view.pendiente)
        self.assertTrue(view.confirmacion.controls)
        self.drop_trigger()
        asyncio.run(view._confirmar(None))
        asyncio.run(view._confirmar(None))
        self.assertIsNone(view.pendiente)
        self.assertEqual(len(self.events('assignment.returned')), 1)

    def test_loan_form_uncertain_response_retries_and_clears_fields(self):
        from views.loan_view import LoanView
        asset = self.asset()
        page = self.page()
        view = LoanView(page, self.loan_controller)
        view.reload()
        view.asset.value = str(asset.id)
        view.responsible.value = 'Persona QA'
        view.deliverer.value = 'Entrega QA'
        view.qty.value = '2'
        view.confirm.value = True
        original = self.loan_controller.registrar
        first = True
        def uncertain(**kwargs):
            nonlocal first
            result = original(**kwargs)
            if first:
                first = False
                raise RuntimeError('Respuesta perdida: QA')
            return result
        with patch.object(self.loan_controller, 'registrar', side_effect=uncertain):
            with self.assertLogs(level='ERROR'):
                asyncio.run(view._save(None))
            self.assertEqual(view.asset.value, str(asset.id))
            asyncio.run(view._save(None))
        self.assertIsNone(view.asset.value)
        self.assertEqual(view.responsible.value, '')
        self.assertFalse(view.save.disabled)
        self.assertEqual(len(view.table.rows), 1)
        self.assertEqual(len(self.events('loan.created')), 1)
        self.assertTrue(page.tasks)

    def test_loan_edit_dialog_retries_after_audit_failure_then_ignores_queued_click(self):
        from views.loan_view import LoanView
        from tests.test_asset_history import walk_controls
        item = self.loans.crear(self.loan(self.asset()))
        page = self.page()
        view = LoanView(page, self.loan_controller)
        asyncio.run(view._edit(SimpleNamespace(control=SimpleNamespace(data=item.id))))
        fields = {c.label: c for c in walk_controls(page.dialog) if getattr(c,'label',None)}
        fields['Responsable'].value = 'Corrección QA'
        fields['Motivo del cambio (obligatorio)'].value = 'Corrección documentada'
        save = page.dialog.actions[-1].on_click
        self.trigger("NEW.event_type='loan.edited'")
        before = self.state()
        asyncio.run(save(None))
        self.assertEqual(before, self.state())
        self.assertIsNotNone(page.dialog)
        self.assertEqual(fields['Responsable'].value, 'Corrección QA')
        self.drop_trigger()
        asyncio.run(save(None))
        asyncio.run(save(None))
        self.assertIsNone(page.dialog)
        self.assertEqual(len(self.events('loan.edited')), 1)

    def test_loan_return_dialog_writes_once_and_clears_notification(self):
        from views.loan_view import LoanView
        item = self.loans.crear(self.loan(self.asset(), due=(date.today()-timedelta(days=1)).isoformat()))
        notifications = NotificationService(self.loans)
        self.assertEqual(len(notifications.pending()), 1)
        page = self.page()
        view = LoanView(page, self.loan_controller)
        asyncio.run(view._return_prompt(SimpleNamespace(control=SimpleNamespace(data=item.id))))
        save = page.dialog.actions[0].on_click
        asyncio.run(save(None))
        asyncio.run(save(None))
        self.assertIsNone(page.dialog)
        self.assertEqual(len(self.events('loan.returned')), 1)
        self.assertEqual(notifications.pending(), [])


if __name__ == '__main__':
    unittest.main()
