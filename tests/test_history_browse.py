"""Consulta y pantalla de Historial: bases temporales, sin inventario empresarial."""

import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import hashlib
import sqlite3
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import flet as ft

import database
from controllers.asset_controller import AssetController
from controllers.history_controller import HistoryController
from history_errors import HistoryBusyError, HistoryStorageError, HistoryValidationError
from history_models import EVENT_KINDS, HistoryEvent, HistoryFilter, HistoryPage, OperationContext
from repositories.history_connection import connection
from repositories.sqlite_history_repository import SQLiteHistoryRepository
from services.asset_history_service import asset_history_transaction, initialize_asset_history
from services.history_browse_service import HistoryBrowseService
from services.history_service import HistoryWriter
from tests.test_asset_history import FakePage, walk_controls
from tests.test_operation_history import OperationFixture, QAActor
from views.history_view import EVENT_LABELS, HistoryView, local_time, snapshot_fields


class BrowseFixture(OperationFixture):
    def setUp(self):
        super().setUp()
        self.service=HistoryBrowseService(self.path)
        self.controller=HistoryController(self.service)

    def seed(self,count):
        with database.get_connection() as db:
            db.executemany("""INSERT INTO assets(codigo,categoria,descripcion,cantidad,unidad,estado,
                disponibilidad,fecha_registro) VALUES (?,'Periféricos',?,5,'Unidad','Operativo','Disponible','2026-01-01')""",
                [(f'QA-BROWSE-{index:05d}',f'Equipo QA {index}') for index in range(count)])
        initialize_asset_history()


class HistoryFilterTests(unittest.TestCase):
    def test_empty_filters_and_fixed_page_size(self):
        result=HistoryController.filters()
        self.assertEqual(result,HistoryFilter(limit=25))

    def test_clean_codes_without_changing_windows_identity_case(self):
        result=HistoryController.filters(code=' tic-per-001 ',actor=' PC\\Luisa ')
        self.assertEqual(result.code,'TIC-PER-001')
        self.assertEqual(result.actor_id,'PC\\Luisa')

    def test_local_dates_include_complete_last_day(self):
        result=HistoryController.filters(start='2026-12-05',end='2026-12-05')
        self.assertEqual(result.from_utc.astimezone(timezone.utc),datetime(2026,12,5,5,tzinfo=timezone.utc))
        self.assertEqual(result.until_utc.astimezone(timezone.utc),datetime(2026,12,6,5,tzinfo=timezone.utc))

    def test_bad_or_inverted_dates_have_clear_errors(self):
        for values in ({'start':'2026-02-30'},{'start':'20261205'},
                       {'start':'2026-12-06','end':'2026-12-05'},{'end':'9999-12-31'}):
            with self.subTest(values=values),self.assertRaises(HistoryValidationError):
                HistoryController.filters(**values)

    def test_invalid_module_action_ids_and_nontext(self):
        for values in ({'module':'sql'},{'event_type':'delete'},{'actor':42},{'code':[]},
                       {'asset_id':True},{'operation_id':'invalid'},{'actor':'x'*513}):
            with self.subTest(values=values),self.assertRaises(HistoryValidationError):
                HistoryController.filters(**values)

    def test_dates_are_displayed_in_colombia(self):
        self.assertEqual(local_time('2026-12-06T04:30:00.000000Z'),'2026-12-05 23:30:00')

    def test_every_event_has_a_spanish_label(self):
        self.assertEqual(set(EVENT_LABELS),set(EVENT_KINDS))


class HistoryBrowseTests(BrowseFixture):
    def test_empty_page_and_missing_event(self):
        self.assertEqual(self.controller.list_events(HistoryFilter()),HistoryPage((),None))
        with self.assertRaisesRegex(HistoryValidationError,'No se encontró'):
            self.controller.get_event(1)

    def test_real_pagination_has_no_duplicates_and_no_json_payloads(self):
        self.seed(61)
        seen=[]; cursor=None; sizes=[]
        while True:
            result=self.service.list_events(HistoryFilter(before_event_id=cursor))
            sizes.append(len(result.items))
            seen.extend(item['event_id'] for item in result.items)
            self.assertTrue(all('before_json' not in row and 'after' not in row for row in result.items))
            cursor=result.next_before_id
            if cursor is None: break
        self.assertEqual(sizes,[25,25,11])
        self.assertEqual(len(set(seen)),61)
        self.assertEqual(seen,sorted(seen,reverse=True))

    def test_new_event_between_pages_does_not_repeat_old_events(self):
        self.seed(30)
        first=self.service.list_events()
        self.asset()
        second=self.service.list_events(HistoryFilter(before_event_id=first.next_before_id))
        ids={row['event_id'] for row in first.items}
        self.assertEqual(len(second.items),5)
        self.assertFalse(ids & {row['event_id'] for row in second.items})
        self.assertGreater(self.service.list_events().items[0]['event_id'],first.items[0]['event_id'])

    def test_asset_code_includes_assignment_loan_and_asset_events(self):
        asset=self.asset()
        assignment=self.assignments.crear(self.assignment(asset,5))
        self.assignment_controller.cerrar(assignment.id,'Devuelta')
        self.loans.crear(self.loan(asset))
        items=self.controller.list_events(self.controller.filters(code=asset.codigo.lower())).items
        self.assertEqual({item['module'] for item in items},{'inventario','asignaciones','prestamos'})
        self.assertTrue(all(item['asset_code']==asset.codigo for item in items))

    def test_assignment_code_filters_only_its_record(self):
        item=self.assignments.crear(self.assignment(self.asset()))
        result=self.service.list_events(HistoryFilter(code=item.codigo))
        self.assertEqual([event['event_type'] for event in result.items],['assignment.created'])

    def test_combined_filters_and_conflicting_related_asset(self):
        asset=self.asset(); other=self.asset()
        self.assignments.crear(self.assignment(asset))
        filters=self.controller.filters(module='asignaciones',event_type='assignment.created',
            code=asset.codigo,actor=QAActor().current().identifier)
        self.assertEqual(len(self.service.list_events(filters).items),1)
        self.assertEqual(self.service.list_events(replace(filters,asset_id=other.id)),HistoryPage((),None))

    def test_date_boundaries_match_recorded_date_not_effective_date(self):
        asset=self.asset()
        dates=((2026,12,5,4,59,59),(2026,12,5,5,0,0),(2026,12,6,4,59,59),(2026,12,6,5,0,0))
        with asset_history_transaction() as db:
            for sequence,values in enumerate(dates):
                before=dict(db.execute('SELECT * FROM assets WHERE id=?',(asset.id,)).fetchone())
                db.execute('UPDATE assets SET observaciones=? WHERE id=?',(str(sequence),asset.id))
                after=dict(db.execute('SELECT * FROM assets WHERE id=?',(asset.id,)).fetchone())
                context=OperationContext.create(QAActor().current(),'asset.edit',{'sequence':sequence},
                    recorded_at=datetime(*values,tzinfo=timezone.utc))
                HistoryWriter().append(db,context,[HistoryEvent('asset.edited','asset',asset.id,asset.codigo,after,before,
                    effective_on='2020-01-01')])
        result=self.controller.list_events(self.controller.filters(start='2026-12-05',end='2026-12-05',event_type='asset.edited'))
        self.assertEqual(len(result.items),2)

    def test_operation_filter_includes_actual_inventory_effect(self):
        assignment=self.assignments.crear(self.assignment(self.asset(),5))
        event=self.service.list_events(HistoryFilter(assignment_id=assignment.id)).items[0]
        group=self.service.list_events(HistoryFilter(operation_id=event['operation_id']))
        self.assertEqual({row['event_type'] for row in group.items},{'assignment.created','asset.updated_by_assignment'})

    def test_snapshot_and_long_text_are_preserved_in_details(self):
        self.seed(1)
        item=self.service.list_events().items[0]
        event=self.service.get_event(item['event_id'])
        self.assertIsNone(event['before'])
        self.assertIsNone(event['effective_on'])
        self.assertEqual(event['origin'],'initial_snapshot')
        fields=snapshot_fields(event)
        self.assertTrue(all(old=='Sin registro anterior' for _,old,_ in fields))

    def test_asset_change_in_loan_is_visible_with_both_codes(self):
        previous=self.asset(); current=self.asset()
        loan=self.loans.crear(self.loan(previous))
        self.loans.actualizar(replace(loan,asset_id=current.id,motivo_edicion='Cambio de equipo QA'))
        row=self.service.list_events(HistoryFilter(event_type='loan.edited')).items[0]
        details=self.service.get_event(row['event_id'])
        changed=next(item for item in snapshot_fields(details) if item[0]=='Activo relacionado')
        self.assertIn(previous.codigo,changed[1]); self.assertIn(current.codigo,changed[2])

    def test_sql_input_and_markup_are_only_data(self):
        self.asset()
        original=self.state()
        for query in ("'; DROP TABLE assets; --",'%','_','<script>alert(1)</script>'):
            result=self.controller.list_events(self.controller.filters(code=query,actor=query))
            self.assertEqual(result.items,())
        self.assertEqual(original,self.state())

    def test_all_queries_are_readonly_and_leave_database_bytes_unchanged(self):
        self.seed(28)
        before=hashlib.sha256(self.path.read_bytes()).hexdigest()
        class Probe(SQLiteHistoryRepository):
            def list_events(inner,db,filters):
                self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],1)
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("UPDATE assets SET descripcion='No permitido'")
                return super().list_events(db,filters)
        service=HistoryBrowseService(self.path,Probe())
        for event in service.list_events().items:
            service.get_event(event['event_id'])
        self.assertEqual(before,hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assert_integrity()

    def test_query_does_not_expire_overdue_loans(self):
        loan=self.loans.crear(self.loan(self.asset(),due=(date.today()-timedelta(days=1)).isoformat()))
        before=self.state()
        self.service.list_events(HistoryFilter(loan_id=loan.id))
        self.assertEqual(before,self.state())
        self.assertEqual(self.rows('SELECT estado FROM loans')[0]['estado'],'Activo')

    def test_missing_database_is_not_created(self):
        missing=self.path.parent/'missing.db'
        with self.assertRaises(HistoryStorageError):
            HistoryBrowseService(missing).list_events()
        self.assertFalse(missing.exists())

    def test_exclusive_lock_is_bounded_and_recovery_preserves_events(self):
        self.asset()
        before=self.state()
        with closing(sqlite3.connect(self.path)) as locker:
            locker.execute('BEGIN EXCLUSIVE')
            start=time.perf_counter()
            with self.assertRaises(HistoryBusyError):
                self.service.list_events()
            self.assertLess(time.perf_counter()-start,1)
            locker.rollback()
        self.assertEqual(len(self.service.list_events().items),1)
        self.assertEqual(before,self.state())


class HistoryViewTests(BrowseFixture):
    def setUp(self):
        super().setUp()
        self.page=FakePage()
        self.view=HistoryView(self.page,self.controller)

    def drain(self):
        while self.page.tasks:
            callback,args=self.page.tasks.pop(0)
            asyncio.run(callback(*args))

    def test_build_queries_only_one_page_and_preserves_table_standard(self):
        self.seed(60)
        with patch.object(self.controller,'list_events',wraps=self.controller.list_events) as query:
            root=self.view.build()
            self.assertEqual(query.call_count,0)
            self.drain()
            self.assertEqual(query.call_count,1)
            self.assertEqual(len(self.view.table.rows),25)
        self.assertTrue(self.view.table.visible_horizontal_scroll_bar)
        self.assertTrue(self.view.table.visible_vertical_scroll_bar)
        self.assertEqual(self.view.table.fixed_top_rows,1)
        self.assertIn(self.view.table,root.controls)

    def test_next_previous_and_filter_reset(self):
        self.seed(30)
        self.view.build(); self.drain()
        first=[row['event_id'] for row in self.view.items]
        self.view._next(None); self.drain()
        self.assertEqual(len(self.view.items),5); self.assertTrue(self.view.next.disabled)
        self.view._previous(None); self.drain()
        self.assertEqual(first,[row['event_id'] for row in self.view.items])
        self.view.code.value='QA-BROWSE-00000'
        self.view.reload(); self.drain()
        self.assertEqual(len(self.view.items),1); self.assertEqual(self.view._cursors,[None])

    def test_invalid_filter_clears_results_and_does_not_query(self):
        self.asset(); self.view.build(); self.drain()
        with patch.object(self.controller,'list_events') as query:
            self.view.start.value='incorrecta'; self.view.reload(); self.drain()
            query.assert_not_called()
        self.assertEqual(self.view.table.rows,[])
        self.assertIn('AAAA-MM-DD',self.view.message.value)

    def test_empty_result_keeps_navigation_clear(self):
        self.view.build(); self.drain()
        self.assertTrue(self.view.previous.disabled); self.assertTrue(self.view.next.disabled)
        self.assertIn('No hay eventos',self.view.message.value)

    def test_query_error_is_recoverable_and_does_not_expose_exception(self):
        self.asset()
        with patch.object(self.controller,'list_events',side_effect=RuntimeError('private path + secret SQL')):
            self.view.build(); self.drain()
        self.assertNotIn('private',self.view.message.value)
        self.assertFalse(self.view.apply.disabled)
        self.view.reload(); self.drain()
        self.assertEqual(len(self.view.items),1)

    def test_late_result_is_ignored_after_new_search(self):
        self.seed(2)
        filters=self.controller.filters()
        self.view._generation=2
        self.view.message.value='Resultado nuevo'
        asyncio.run(self.view._load(1,filters,[None]))
        self.assertEqual(self.view.message.value,'Resultado nuevo')
        self.assertEqual(self.view.items,())

    def test_detail_full_text_and_changed_only_toggle(self):
        asset=self.asset()
        long_text="<b>Texto literal</b> ' SQL Ñ "*100
        with asset_history_transaction() as db:
            before=dict(db.execute('SELECT * FROM assets WHERE id=?',(asset.id,)).fetchone())
            db.execute('UPDATE assets SET observaciones=? WHERE id=?',(long_text,asset.id))
            after=dict(db.execute('SELECT * FROM assets WHERE id=?',(asset.id,)).fetchone())
            HistoryWriter().append(db,OperationContext.create(QAActor().current(),'asset.edit',{}),
                [HistoryEvent('asset.edited','asset',asset.id,asset.codigo,after,before)])
        event=self.service.get_event(self.service.list_events().items[0]['event_id'])
        self.assertEqual(snapshot_fields(event),[('Observaciones','Sin dato',long_text)])
        self.view._detail(event)
        texts=[control.value for control in walk_controls(self.page.dialog.content) if isinstance(control,ft.Text)]
        self.assertIn(long_text,texts)
        toggle=next(c for c in walk_controls(self.page.dialog.content) if isinstance(c,ft.Checkbox))
        toggle.value=True; toggle.on_change(None)
        self.assertGreater(len(snapshot_fields(event,True)),1)

    def test_detail_links_to_same_operation_then_clear(self):
        item=self.assignments.crear(self.assignment(self.asset(),5))
        summary=self.service.list_events(HistoryFilter(assignment_id=item.id)).items[0]
        self.view._open_detail(SimpleNamespace(control=SimpleNamespace(data=summary['event_id'])))
        self.drain()
        self.assertIsNotNone(self.page.dialog)
        self.page.dialog.actions[1].on_click(None); self.drain()
        self.assertEqual(len(self.view.items),2)
        self.assertTrue(self.view.context.visible)
        self.view._clear(None); self.drain()
        self.assertFalse(self.view.context.visible)
        self.assertEqual(self.view._relation,{})

    def test_asset_link_includes_previous_events(self):
        item=self.assignments.crear(self.assignment(self.asset(),5))
        event=self.service.get_event(self.service.list_events(HistoryFilter(assignment_id=item.id)).items[0]['event_id'])
        self.view._detail(event)
        self.page.dialog.actions[0].on_click(None); self.drain()
        self.assertTrue(all(row['asset_id']==item.asset_id for row in self.view.items))
        self.assertEqual(len(self.view.items),3)

    def test_missing_detail_does_not_open_dialog(self):
        self.view._open_detail(SimpleNamespace(control=SimpleNamespace(data=99999)))
        self.drain()
        self.assertIsNone(self.page.dialog)
        self.assertIn('No se encontró',self.view.message.value)

    def test_shell_keeps_existing_positions_and_loads_history_lazily(self):
        from views.shell import InventoryShell
        shell=InventoryShell(self.page,AssetController(self.assets),self.assignment_controller,self.loan_controller,self.controller)
        self.assertEqual([d.label for d in shell.menu.destinations],
            ['Registrar activo','Inventario','Asignaciones','Préstamos','Notificaciones','Historial'])
        self.assertEqual(self.page.tasks,[])
        shell._indice_visible=0
        shell._vistas={0:ft.Container()}
        shell._panel=ft.Column(controls=[shell._vistas[0]])
        shell._cambiar_vista(SimpleNamespace(control=SimpleNamespace(selected_index=5)))
        root=shell._vistas[5]
        self.assertFalse(shell._vistas[0].visible)
        shell._indice_visible=0
        shell._cambiar_vista(SimpleNamespace(control=SimpleNamespace(selected_index=5)))
        self.assertIs(root,shell._vistas[5])
        self.assertEqual(len(shell._panel.controls),2)


if __name__=='__main__':
    unittest.main()
