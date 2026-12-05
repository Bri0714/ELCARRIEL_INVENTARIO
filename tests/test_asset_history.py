"""Integración real de Activos + Historial sobre bases exclusivamente temporales."""

from concurrent.futures import ThreadPoolExecutor
import asyncio
import importlib.util
from dataclasses import replace
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import database
from controllers.asset_controller import AssetController
from history_errors import HistoryBusyError, HistoryConflictError, HistoryStorageError, HistoryValidationError
from history_models import Actor, HistoryFilter
from models import Asset, Assignment, CategoriaActivo, EstadoActivo, Loan
from repositories.sqlite_asset_repository import SQLiteAssetRepository
from repositories.sqlite_assignment_repository import SqliteAssignmentRepository
from repositories.sqlite_loan_repository import SqliteLoanRepository
from services.asset_actions import AssetActions
from services.asset_history_service import AssetHistoryService, initialize_asset_history
from services.asset_request_service import AssetRequest
from services.history_service import HistoryWriter, HistoryQueryService


class QAActor:
    def current(self):
        return Actor('windows', 'qa\\operador', 'QA\\Operador', 'test')


class AssetHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='asset_history_')
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'qa.db'
        self.db_patch = patch.object(database, 'DATABASE_PATH', self.path)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        database.initialize_database()
        initialize_asset_history()
        self.history = AssetHistoryService(actor_provider=QAActor())
        self.repo = SQLiteAssetRepository(self.history)
        self.actions = AssetActions(self.history)

    def new(self, **values):
        return Asset(CategoriaActivo.PERIFERICOS, 'Equipo QA', cantidad=5, **values)

    def create(self, **values):
        return self.repo.crear(self.new(**values))

    def rows(self, sql, args=()):
        with database.get_connection() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def state(self):
        return {name: self.rows(f'SELECT * FROM {name} ORDER BY 1') for name in
                ('assets', 'assignments', 'loans', 'history_operations', 'history_events')}

    def event(self, event_type):
        return self.rows('''SELECT e.*, o.origin, o.correlation_id FROM history_events e
            JOIN history_operations o USING(operation_id)
            WHERE event_type=? ORDER BY event_id DESC''', (event_type,))[0]

    def edit(self, asset, **changes):
        values = dict(descripcion='Equipo corregido', marca='Marca QA', modelo='Modelo QA',
                      serial='QA123', estado='Operativo', observaciones='Revisado', motivo='Corrección comprobada')
        values.update(changes)
        self.actions.editar(asset, self.actions.consultar(asset.id), **values)

    def assign(self, asset, quantity=2, name='Responsable QA'):
        return SqliteAssignmentRepository().crear(Assignment(asset_id=asset.id, responsable=name, cantidad=quantity))

    def loan(self, asset, quantity=2):
        return SqliteLoanRepository().crear(Loan(
            asset_id=asset.id, responsable='Responsable QA', persona_entrega='Entrega QA', cantidad=quantity,
            estado_equipo_salida=EstadoActivo.OPERATIVO, fecha_prestamo=date.today().isoformat(),
            fecha_vencimiento=(date.today()+timedelta(days=1)).isoformat(),
        ))

    def retire(self, asset, quantity, **kwargs):
        self.actions.retirar(asset, self.actions.consultar(asset.id), 'Otra', 'Retiro QA', str(quantity), **kwargs)

    def failing_trigger(self, condition="1"):
        with database.get_connection() as db:
            db.execute(f"""CREATE TRIGGER qa_fail_history BEFORE INSERT ON history_events
                WHEN {condition} BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END""")

    def test_create_records_generated_code_actor_quantity_and_snapshot(self):
        asset = self.create()
        event = self.event('asset.created')
        self.assertEqual(event['quantity_delta'], 5)
        self.assertIsNone(event['before_json'])
        self.assertEqual(json.loads(event['after_json']), self.actions.consultar(asset.id)[0])
        self.assertEqual(event['entity_code_snapshot'], asset.codigo)
        self.assertEqual(event['actor_id'], 'qa\\operador')
        self.assertEqual(event['origin'], 'manual')

    def test_controller_preserves_validation_and_propagates_token(self):
        controller = AssetController(self.repo)
        payload = dict(categoria='Periféricos', descripcion='QA', marca='', modelo='', serial='',
                       cantidad='5', unidad='Unidad', estado='Operativo', disponibilidad='Disponible')
        token = str(uuid4())
        first = controller.registrar(**payload, operation_id=token)
        again = controller.registrar(**payload, operation_id=token)
        self.assertEqual(first.id, again.id)
        before = self.state()
        with self.assertRaises(ValueError):
            controller.registrar(**(payload | {'cantidad': 'abc'}))
        self.assertEqual(before, self.state())

    def test_create_retry_does_not_duplicate_or_use_next_code(self):
        token = str(uuid4())
        first = self.repo.crear(self.new(), operation_id=token)
        again = self.repo.crear(replace(self.new(), fecha_registro='2099-01-01'), operation_id=token)
        self.assertEqual(first, again)
        self.assertEqual(len(self.rows('SELECT * FROM assets')), 1)
        self.assertEqual(len(self.rows('SELECT * FROM history_operations')), 1)

    def test_create_changed_payload_same_token_is_conflict(self):
        token = str(uuid4())
        self.repo.crear(self.new(), operation_id=token)
        before = self.state()
        with self.assertRaises(HistoryConflictError):
            self.repo.crear(replace(self.new(), descripcion='Diferente'), operation_id=token)
        self.assertEqual(before, self.state())

    def test_create_audit_failure_rolls_back_and_does_not_publish_identity(self):
        self.failing_trigger()
        asset = self.new()
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.repo.crear(asset)
        self.assertIsNone(asset.id)
        self.assertIsNone(asset.codigo)
        self.assertEqual(before, self.state())

    def test_edit_records_before_after_reason_and_keeps_code_and_quantity(self):
        asset = self.create()
        before = self.actions.consultar(asset.id)[0]
        self.edit(asset)
        event = self.event('asset.edited')
        self.assertEqual(json.loads(event['before_json']), before)
        self.assertEqual(json.loads(event['after_json']), self.actions.consultar(asset.id)[0])
        self.assertEqual(event['reason_text'], 'Corrección comprobada')
        self.assertEqual(event['quantity_delta'], 0)
        self.assertEqual(self.repo.obtener_por_id(asset.id).codigo, asset.codigo)

    def test_no_change_does_not_fabricate_an_event(self):
        asset = self.create()
        self.edit(asset)
        before = self.state()
        self.edit(self.repo.obtener_por_id(asset.id))
        self.assertEqual(before, self.state())

    def test_edit_retry_uses_saved_operation_before_stale_form_check(self):
        asset = self.create()
        original = self.actions.consultar(asset.id)
        args = (asset, original, 'Editado', '', '', '', 'Operativo', '', 'Corrección')
        token = str(uuid4())
        self.actions.editar(*args, operation_id=token)
        before = self.state()
        self.actions.editar(*args, operation_id=token)
        self.assertEqual(before, self.state())

    def test_edit_stale_snapshot_rejected_without_event(self):
        asset = self.create()
        original = self.actions.consultar(asset.id)
        self.edit(asset)
        before = self.state()
        with self.assertRaisesRegex(ValueError, 'cambió'):
            self.actions.editar(asset, original, 'Otro', '', '', '', 'Operativo', '', 'Motivo')
        self.assertEqual(before, self.state())

    def test_edit_missing_reason_and_retire_invalid_values_do_not_write(self):
        asset = self.create()
        before = self.state()
        with self.assertRaises(ValueError):
            self.edit(asset, motivo=' ')
        for quantity in ('', '0', '-1', '1.5', '6', '1e2', '9'*20):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                self.retire(asset, quantity)
        with self.assertRaises(ValueError):
            self.actions.retirar(asset, self.actions.consultar(asset.id), 'Desconocida', 'QA', '1')
        self.assertEqual(before, self.state())

    def test_edit_audit_failure_rolls_back_business(self):
        asset = self.create()
        self.failing_trigger()
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.edit(asset)
        self.assertEqual(before, self.state())

    def test_repository_update_also_records_and_is_idempotent(self):
        asset = self.create()
        changed = replace(asset, descripcion='Editado por repositorio')
        token = str(uuid4())
        self.repo.actualizar(changed, operation_id=token)
        before = self.state()
        self.repo.actualizar(changed, operation_id=token)
        self.assertEqual(before, self.state())
        self.assertEqual(json.loads(self.event('asset.edited')['after_json'])['descripcion'], changed.descripcion)

    def test_repository_update_missing_asset_or_wrong_code_does_not_write(self):
        asset = self.create()
        before = self.state()
        for candidate in (replace(asset, id=9999), replace(asset, codigo='TIC-PER-999')):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                self.repo.actualizar(candidate)
        self.assertEqual(before, self.state())

    def test_partial_retirement_preserves_free_quantity_and_records_delta(self):
        asset = self.create()
        self.retire(asset, 2)
        event = self.event('asset.retired_partial')
        self.assertEqual(event['quantity_delta'], -2)
        self.assertEqual(event['reason_code'], 'Otra')
        self.assertEqual(event['reason_text'], 'Retiro QA')
        current = self.actions.consultar(asset.id)[0]
        self.assertEqual(event['effective_on'], current['fecha_baja'])
        self.assertEqual(current['cantidad'], 3)
        self.assertEqual(current['disponibilidad'], 'Disponible')

    def test_partial_retirement_does_not_close_assignment(self):
        asset = self.create()
        assignment = self.assign(asset)
        self.retire(asset, 3)
        current = self.actions.consultar(asset.id)[0]
        self.assertEqual(current['cantidad'], 2)
        self.assertEqual(current['disponibilidad'], 'Asignado')
        self.assertEqual(SqliteAssignmentRepository().obtener_por_id(assignment.id).estado, 'Activa')
        # fix: ahora el alta de la asignación sí se audita; la baja parcial no debe cerrarla.
        self.assertFalse(self.rows("SELECT * FROM history_events WHERE event_type='assignment.closed_by_retirement'"))

    def test_total_retirement_records_all_closed_assignments_same_operation(self):
        asset = self.create()
        self.assign(asset, 2)
        self.assign(asset, 3, 'Otra persona QA')
        self.retire(asset, 5)
        event = self.event('asset.retired_total')
        related = self.rows('''SELECT e.*, o.correlation_id FROM history_events e
            JOIN history_operations o USING(operation_id) WHERE operation_id=? ORDER BY event_id''', (event['operation_id'],))
        self.assertEqual(len(related), 3)
        self.assertEqual(len({e['correlation_id'] for e in related}), 1)
        self.assertEqual(len({e['actor_id'] for e in related}), 1)
        for closed in related[1:]:
            self.assertEqual(closed['event_type'], 'assignment.closed_by_retirement')
            self.assertEqual(json.loads(closed['before_json'])['estado'], 'Activa')
            self.assertEqual(json.loads(closed['after_json'])['estado'], 'Cerrada por baja')
            self.assertEqual(closed['quantity_delta'], 0)
        current = self.actions.consultar(asset.id)[0]
        self.assertEqual(current['cantidad'], 0)
        self.assertEqual(current['disponibilidad'], 'Dado de baja')
        self.assertEqual(json.loads(event['after_json']), current)

    def test_retirement_retry_does_not_reduce_quantity_again(self):
        for complete in (False, True):
            asset = self.create()
            original = self.actions.consultar(asset.id)
            token = str(uuid4())
            args = (asset, original, 'Otra', 'QA', '5' if complete else '2')
            self.actions.retirar(*args, operation_id=token)
            before = self.state()
            self.actions.retirar(*args, operation_id=token)
            self.assertEqual(before, self.state())

    def test_late_assignment_event_failure_rolls_back_asset_closures_and_all_events(self):
        asset = self.create()
        self.assign(asset, 2)
        self.assign(asset, 3, 'Otro QA')
        self.failing_trigger("NEW.event_type='assignment.closed_by_retirement' AND NEW.assignment_id=2")
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            self.retire(asset, 5)
        self.assertEqual(before, self.state())

    def test_active_and_overdue_loans_block_retirement_of_occupied_units(self):
        asset = self.create()
        loan = self.loan(asset, 3)
        for state in ('Activo', 'Vencido'):
            with database.get_connection() as db:
                db.execute('UPDATE loans SET estado=? WHERE id=?', (state, loan.id))
            before = self.state()
            for quantity in (3, 5):
                with self.subTest(state=state, quantity=quantity), self.assertRaisesRegex(ValueError, 'prestamos|préstamos'):
                    self.retire(asset, quantity)
            self.assertEqual(before, self.state())

    def test_partial_retirement_with_loan_then_return_preserves_inventory(self):
        asset = self.create()
        loan = self.loan(asset, 3)
        self.retire(asset, 2)
        self.assertEqual(self.actions.consultar(asset.id)[0]['cantidad'], 3)
        SqliteLoanRepository().devolver(loan.id, 'Operativo', 'QA')
        current = self.actions.consultar(asset.id)[0]
        self.assertEqual((current['cantidad'], current['disponibilidad']), (3, 'Disponible'))
        self.retire(self.repo.obtener_por_id(asset.id), 3)
        self.assertEqual(self.actions.consultar(asset.id)[0]['cantidad'], 0)

    def test_legacy_loan_without_detail_remains_blocked(self):
        asset = self.create()
        with database.get_connection() as db:
            db.execute("UPDATE assets SET disponibilidad='En préstamo' WHERE id=?", (asset.id,))
        before = self.state()
        with self.assertRaisesRegex(ValueError, 'confirmar'):
            self.retire(asset, 1)
        self.assertEqual(before, self.state())

    def test_busy_base_gives_quick_public_error_and_same_request_can_retry(self):
        token = str(uuid4())
        with database.get_connection() as blocker:
            blocker.execute('BEGIN IMMEDIATE')
            started = time.perf_counter()
            with self.assertRaises(HistoryBusyError):
                self.repo.crear(self.new(), operation_id=token)
            self.assertLess(time.perf_counter()-started, 1.5)
        self.repo.crear(self.new(), operation_id=token)
        self.assertEqual(len(self.rows('SELECT * FROM assets')), 1)

    def test_failure_at_commit_rolls_back_asset_and_events(self):
        with database.get_connection() as db:
            db.execute('CREATE TABLE qa_deferred (asset_id INTEGER REFERENCES assets(id) DEFERRABLE INITIALLY DEFERRED)')
        class CommitFailure(HistoryWriter):
            def append(self, db, context, events):
                result = super().append(db, context, events)
                db.execute('INSERT INTO qa_deferred VALUES (999999)')
                return result
        repo = SQLiteAssetRepository(AssetHistoryService(CommitFailure(), QAActor()))
        asset = self.new()
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            repo.crear(asset)
        self.assertEqual(before, self.state())
        self.assertIsNone(asset.id)
        self.assertFalse(self.rows('SELECT * FROM qa_deferred'))

    def test_simultaneous_same_request_is_exactly_once(self):
        barrier = threading.Barrier(2)
        token = str(uuid4())
        def worker():
            barrier.wait()
            return self.repo.crear(self.new(), operation_id=token).id
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: worker(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(self.rows('SELECT * FROM assets')), 1)
        self.assertEqual(len(self.rows('SELECT * FROM history_events')), 1)

    def test_simultaneous_different_requests_get_distinct_asset_codes(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.create().codigo, range(2)))
        self.assertEqual(len(set(results)), 2)
        self.assertEqual(len(self.rows('SELECT * FROM history_events')), 2)

    def test_sql_text_and_unicode_are_data_in_business_and_history(self):
        text = "Equipo Ñ '); DROP TABLE assets; -- 🖨"
        asset = self.repo.crear(replace(self.new(), descripcion=text))
        self.edit(asset, observaciones=text, motivo=text)
        event = self.event('asset.edited')
        self.assertEqual(json.loads(event['after_json'])['observaciones'], text)
        self.assertEqual(event['reason_text'], text)
        self.assertEqual(self.actions.consultar(asset.id)[0]['descripcion'], 'Equipo corregido')

    def test_invalid_operation_id_and_actor_failure_leave_no_changes(self):
        before = self.state()
        with self.assertRaises(HistoryValidationError):
            self.repo.crear(self.new(), operation_id="'; DROP TABLE assets; --")
        with patch.object(self.history.actor_provider, 'current', side_effect=HistoryValidationError('Cuenta no disponible')):
            with self.assertRaises(HistoryValidationError):
                self.create()
        self.assertEqual(before, self.state())

    def test_no_schema_fails_closed_without_saving_asset(self):
        other = self.path.parent / 'unprepared.db'
        with patch.object(database, 'DATABASE_PATH', other):
            database.initialize_database()
            with self.assertRaises(HistoryStorageError):
                self.create()
            self.assertFalse(self.rows('SELECT * FROM assets'))

    def test_query_filters_and_original_event_remain_stable_after_edit(self):
        asset = self.create()
        original_event = self.event('asset.created')
        self.edit(asset)
        self.assertEqual(original_event, self.event('asset.created'))
        query = HistoryQueryService(self.path)
        results = query.list_events(HistoryFilter(asset_id=asset.id))
        self.assertIsNotNone(results)
        with database.get_connection() as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_baseline_existing_assets_is_honest_idempotent_and_preserves_business(self):
        with database.get_connection() as db:
            db.execute("""INSERT INTO assets(codigo,categoria,descripcion,cantidad,unidad,estado,disponibilidad,fecha_registro)
                VALUES ('QA-ANTERIOR','Periféricos','Anterior',5,'Unidad','Operativo','Disponible','2020-01-01')""")
        previous = self.rows('SELECT * FROM assets')
        self.assertEqual(initialize_asset_history(), 1)
        self.assertEqual(previous, self.rows('SELECT * FROM assets'))
        event = self.event('entity.initial_snapshot')
        self.assertIsNone(event['effective_on'])
        self.assertIsNone(event['before_json'])
        self.assertEqual(event['quantity_delta'], 0)
        self.assertEqual(event['origin'], 'initial_snapshot')
        before = self.state()
        self.assertEqual(initialize_asset_history(), 0)
        self.assertEqual(before, self.state())

    def test_baseline_does_not_add_snapshot_for_already_audited_assets(self):
        self.create()
        before = self.state()
        self.assertEqual(initialize_asset_history(), 0)
        self.assertEqual(before, self.state())

    def test_request_token_retained_on_retry_changed_on_edit_and_cleared_on_success(self):
        request = AssetRequest()
        first = request.identify({'valor': 'A'})
        self.assertEqual(first, request.identify({'valor': 'A'}))
        self.assertNotEqual(first, request.identify({'valor': 'B'}))
        request.clear()
        self.assertNotEqual(first, request.identify({'valor': 'A'}))

    def test_baseline_more_than_one_batch_has_no_skips_and_is_atomic_on_failure(self):
        with database.get_connection() as db:
            db.executemany("""INSERT INTO assets(codigo,categoria,descripcion,cantidad,unidad,estado,disponibilidad,fecha_registro)
                VALUES (?,'Periféricos','Anterior',1,'Unidad','Operativo','Disponible','2020-01-01')""",
                [(f'QA-OLD-{i}',) for i in range(505)])
        self.failing_trigger('NEW.asset_id=502')
        before = self.state()
        with self.assertRaises(HistoryStorageError):
            initialize_asset_history()
        self.assertEqual(before, self.state())
        with database.get_connection() as db:
            db.execute('DROP TRIGGER qa_fail_history')
        self.assertEqual(initialize_asset_history(), 505)
        self.assertEqual(initialize_asset_history(), 0)
        events = self.rows('SELECT asset_id FROM history_events')
        self.assertEqual(len({row['asset_id'] for row in events}), 505)

    def test_headless_form_registers_clears_fields_and_retries_uncertain_response_once(self):
        from views.asset_form_view import AssetFormView
        page = FakePage()
        controller = AssetController(self.repo)
        view = AssetFormView(page, controller)
        for field, value in dict(categoria='Periféricos', descripcion='Activo de formulario', cantidad='5',
                                 unidad='Unidad', estado='Operativo', disponibilidad='Disponible').items():
            getattr(view, field).value = value
        original = controller.registrar
        first = True
        def uncertain(**kwargs):
            nonlocal first
            result = original(**kwargs)
            if first:
                first = False
                raise RuntimeError('Respuesta perdida después del commit: simulación QA')
            return result
        with patch.object(controller, 'registrar', side_effect=uncertain):
            with self.assertLogs(level='ERROR'):
                view._guardar(None)
            self.assertEqual(view.descripcion.value, 'Activo de formulario')
            self.assertFalse(view.boton_guardar.disabled)
            view._guardar(None)
        self.assertEqual(view.descripcion.value, '')
        self.assertIn('correctamente', view.mensaje.value)
        self.assertEqual(len(self.rows('SELECT * FROM assets')), 1)
        self.assertEqual(len(self.rows('SELECT * FROM history_events')), 1)
        self.assertTrue(page.tasks)  # El aviso sigue usando la caducidad existente.

    def test_headless_edit_dialog_saves_history_and_ignores_second_queued_click(self):
        from views.asset_action_dialog import abrir_accion
        asset = self.create()
        page = FakePage()
        refreshed = []
        with patch('views.asset_action_dialog.AssetActions', return_value=self.actions):
            abrir_accion(page, asset, False, lambda: refreshed.append(True))
        fields = {c.label: c for c in walk_controls(page.dialog) if getattr(c, 'label', None)}
        fields['Descripción'].value = 'Edición desde diálogo'
        fields['Motivo de la edición'].value = 'Corrección QA'
        button = page.dialog.actions[-1]
        asyncio.run(button.on_click(None))
        asyncio.run(button.on_click(None))
        self.assertIsNone(page.dialog)
        self.assertEqual(refreshed, [True])
        self.assertEqual(json.loads(self.event('asset.edited')['after_json'])['descripcion'], 'Edición desde diálogo')
        self.assertEqual(len(self.rows("SELECT * FROM history_events WHERE event_type='asset.edited'")), 1)

    def test_headless_retirement_dialog_preserves_inputs_after_failure_then_saves_once(self):
        from views.asset_action_dialog import abrir_accion
        asset = self.create()
        self.assign(asset, 5)
        page = FakePage()
        with patch('views.asset_action_dialog.AssetActions', return_value=self.actions):
            abrir_accion(page, asset, True, lambda: None)
        fields = {c.label: c for c in walk_controls(page.dialog) if getattr(c, 'label', None)}
        fields['Cantidad a retirar'].value = '5'
        fields['Causa de baja'].value = 'Otra'
        fields['Detalle obligatorio'].value = 'Baja QA'
        button = page.dialog.actions[-1]
        self.failing_trigger("NEW.event_type='assignment.closed_by_retirement'")
        before = self.state()
        with self.assertLogs(level='ERROR'):
            asyncio.run(button.on_click(None))
        self.assertEqual(before, self.state())
        self.assertIsNotNone(page.dialog)
        self.assertEqual(fields['Detalle obligatorio'].value, 'Baja QA')
        with database.get_connection() as db:
            db.execute('DROP TRIGGER qa_fail_history')
        asyncio.run(button.on_click(None))
        self.assertIsNone(page.dialog)
        self.assertEqual(len(self.rows("SELECT * FROM history_events WHERE event_type='asset.retired_total'")), 1)
        self.assertEqual(len(self.rows("SELECT * FROM history_events WHERE event_type='assignment.closed_by_retirement'")), 1)

    def test_late_second_loan_is_checked_even_when_original_asset_fields_are_unchanged(self):
        asset = self.create()
        self.loan(asset, 2)
        original = self.actions.consultar(asset.id)
        self.loan(asset, 2)
        self.assertEqual(original, self.actions.consultar(asset.id))
        before = self.state()
        with self.assertRaisesRegex(ValueError, '1 libre'):
            self.actions.retirar(asset, original, 'Otra', 'QA', '2')
        self.assertEqual(before, self.state())

    def test_concurrent_loan_and_retirement_cannot_overcommit_stock(self):
        asset = self.create()
        self.loan(asset, 1)
        original = self.actions.consultar(asset.id)
        barrier = threading.Barrier(2)
        def retire():
            barrier.wait()
            try:
                self.actions.retirar(asset, original, 'Otra', 'QA', '2')
                return True
            except (ValueError, HistoryBusyError):
                return False
        def lend():
            barrier.wait()
            try:
                self.loan(asset, 3)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(retire), pool.submit(lend)
            self.assertEqual(sum((first.result(), second.result())), 1)
        total = self.actions.consultar(asset.id)[0]['cantidad']
        reserved = self.rows("SELECT SUM(cantidad) AS reserved FROM loans WHERE asset_id=?", (asset.id,))[0]['reserved']
        self.assertLessEqual(reserved, total)

    def test_notifications_remain_until_overdue_loan_returned_after_partial_retirement(self):
        from services.notification_service import NotificationService
        asset = self.create()
        loan = self.loan(asset, 2)
        yesterday = (date.today()-timedelta(days=1)).isoformat()
        with database.get_connection() as db:
            db.execute('UPDATE loans SET fecha_prestamo=?,fecha_vencimiento=? WHERE id=?', (yesterday, yesterday, loan.id))
        notifications = NotificationService(SqliteLoanRepository())
        self.assertEqual(len(notifications.pending()), 1)
        self.retire(asset, 3)
        self.assertEqual(len(notifications.pending()), 1)
        SqliteLoanRepository().devolver(loan.id, 'Operativo', 'QA')
        self.assertEqual(notifications.pending(), [])

    def test_startup_smoke_builds_real_shell_with_prepared_history(self):
        page = FakePage()
        source = Path(__file__).resolve().parents[1]/'main.py'
        spec = importlib.util.spec_from_file_location('qa_main', source)
        main = importlib.util.module_from_spec(spec)
        with patch('flet.run') as run:
            spec.loader.exec_module(main)
            run.assert_called_once()
        main.main(page)
        self.assertEqual(page.title, 'EL CARRIEL')
        self.assertTrue(page.controls)
        self.assertTrue(page.tasks)
        self.assertFalse(self.rows('SELECT * FROM assets'))

    def test_startup_history_failure_does_not_enable_unaudited_forms(self):
        page = FakePage()
        spec = importlib.util.spec_from_file_location('qa_main_failure', Path(__file__).resolve().parents[1]/'main.py')
        main = importlib.util.module_from_spec(spec)
        with patch('flet.run'):
            spec.loader.exec_module(main)
        with patch.object(main, 'initialize_asset_history', side_effect=HistoryStorageError('QA')):
            with self.assertLogs(level='ERROR'):
                main.main(page)
        self.assertEqual(len(page.controls), 1)
        self.assertIn('No se pudo abrir', page.controls[0].value)
        self.assertFalse(page.tasks)


class FakePage:
    """Página sin ventana; usa controles y manejadores Flet reales."""
    def __init__(self):
        self.dialog = None
        self.tasks = []
        self.controls = []
        self.window = SimpleNamespace()
        self.width = 1280
        self.height = 900
        self.services = []

    def add(self, *controls):
        self.controls.extend(controls)

    def update(self):
        pass

    def run_task(self, fn, *args):
        self.tasks.append((fn, args))

    def show_dialog(self, dialog):
        self.dialog = dialog

    def pop_dialog(self):
        self.dialog = None


def walk_controls(control):
    yield control
    children = list(getattr(control, 'controls', None) or [])
    content = getattr(control, 'content', None)
    if content is not None and not isinstance(content, str):
        children.append(content)
    for child in children:
        yield from walk_controls(child)


if __name__ == '__main__':
    unittest.main()
