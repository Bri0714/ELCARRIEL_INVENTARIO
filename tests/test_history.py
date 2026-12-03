"""Pruebas del núcleo sobre copias temporales; nunca usan la base real."""

from dataclasses import replace
from contextlib import closing
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from history_models import Actor, OperationContext, HistoryEvent, HistoryFilter
from history_errors import (HistoryValidationError, HistoryConflictError, HistoryStorageError,
                            HistoryBusyError, HistorySchemaError)
from services.history_actor_service import WindowsActorProvider
from services.history_service import HistoryWriter, HistoryQueryService
from repositories.sqlite_history_repository import SQLiteHistoryRepository
from repositories.history_connection import connection, transaction
from migrations.history_v1 import migrate, verify_schema
from history_models import canonical_json
from repositories.sqlite_history_repository import EVENT_COLUMNS, EVENT_INSERT, OPERATION_COLUMNS, OPERATION_INSERT


ROOT = Path(__file__).resolve().parents[1]
# fix: fixture sintética reproducible; ninguna prueba lee la base empresarial.
def create_business_fixture(path):
    import database
    with patch.object(database, "DATABASE_PATH", path):
        database.initialize_database()
QA_ACTOR = Actor("windows", "qa\\operador", "QA\\Operador", "test")


def copy_database(source, destination):
    # fix: el contexto de sqlite confirma/revierte, pero no cierra el archivo en Windows.
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as source_db:
        with closing(sqlite3.connect(destination)) as target:
            source_db.backup(target)


def business_fingerprint(db):
    from hashlib import sha256
    result = {}
    for table in ("assets", "assignments", "loans"):
        records = [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
        result[table] = sha256(json.dumps(records, ensure_ascii=False).encode()).hexdigest()
    result["schema"] = [tuple(row) for row in db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE tbl_name IN ('assets','assignments','loans') ORDER BY type,name")]
    return result


def create_asset(db, code="QA-HISTORY-001"):
    cursor = db.execute("""INSERT INTO assets (codigo,categoria,descripcion,cantidad,unidad,estado,disponibilidad,fecha_registro)
        VALUES (?,?,?,5,'Unidad','Operativo','Disponible','2026-12-01')""", (code, "Periféricos", "Activo QA"))
    return cursor.lastrowid


def snapshot(db, asset_id):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    try:
        return dict(cursor.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone())
    finally:
        cursor.close()


def initial_event(db, asset_id):
    data = snapshot(db, asset_id)
    return HistoryEvent("entity.initial_snapshot", "asset", asset_id, data["codigo"], data)


def initial_context(**kwargs):
    return OperationContext.create(Actor.system(), "initial_snapshot", {"fixture": "QA"}, origin="initial_snapshot", **kwargs)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="history_test_", dir=tempfile.gettempdir())
        assert Path(self.temp.name).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.db"
        create_business_fixture(self.path)
        with transaction(self.path) as db:
            migrate(db)
            self.asset_id = create_asset(db)
        self.writer = HistoryWriter()
        self.query = HistoryQueryService(self.path)

    def record_initial(self, context=None, **changes):
        with transaction(self.path) as db:
            event = replace(initial_event(db, self.asset_id), **changes)
            return self.writer.append(db, context or initial_context(), [event])

    def counts(self):
        with connection(self.path, readonly=True) as db:
            return tuple(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("history_operations", "history_events"))

    def test_migration_preserves_data_and_can_repeat_with_events(self):
        self.record_initial()
        with transaction(self.path) as db:
            before = business_fingerprint(db)
            schema = list(db.execute("SELECT sql FROM sqlite_master ORDER BY type,name"))
            self.assertFalse(migrate(db))
            self.assertFalse(migrate(db))
            self.assertEqual(before, business_fingerprint(db))
            self.assertEqual(schema, list(db.execute("SELECT sql FROM sqlite_master ORDER BY type,name")))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.counts(), (1, 1))

    def test_first_migration_preserves_all_original_tables(self):
        other = Path(self.temp.name) / "original.db"
        create_business_fixture(other)
        with transaction(other) as db:
            before = business_fingerprint(db)
            self.assertTrue(migrate(db))
            self.assertEqual(before, business_fingerprint(db))

    def test_migration_rolls_back_when_ddl_fails(self):
        other = Path(self.temp.name) / "failed.db"
        create_business_fixture(other)
        with transaction(other) as db:
            before = business_fingerprint(db)
            def deny_index(action, name, *_):
                return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_CREATE_INDEX and name == "history_idx_asset" else sqlite3.SQLITE_OK
            db.set_authorizer(deny_index)
            with self.assertRaises(HistoryStorageError):
                migrate(db)
            db.set_authorizer(None)
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE substr(name,1,8)='history_'").fetchall())
            self.assertEqual(before, business_fingerprint(db))
            self.assertTrue(migrate(db))

    def test_schema_drift_is_detected_without_repair_or_data_change(self):
        with transaction(self.path) as db:
            db.execute("DROP INDEX history_idx_asset")
        with transaction(self.path) as db:
            before = business_fingerprint(db)
            with self.assertRaises(HistorySchemaError):
                migrate(db)
            self.assertEqual(before, business_fingerprint(db))
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name='history_idx_asset'").fetchall())

    def test_missing_business_schema_and_active_transaction_are_rejected(self):
        other = Path(self.temp.name) / "empty.db"
        sqlite3.connect(other).close()
        with transaction(other) as db:
            with self.assertRaises(HistorySchemaError):
                migrate(db)
        with connection(self.path) as db:
            with self.assertRaises(HistoryValidationError):
                migrate(db)

    def test_save_get_query_and_nonexistent_event(self):
        result = self.record_initial()
        self.assertFalse(result.replayed)
        page = self.query.list_events()
        self.assertEqual(len(page.items), 1)
        self.assertIsNone(page.next_before_id)
        self.assertNotIn("after_json", page.items[0])
        detail = self.query.get_event(result.event_ids[0])
        self.assertEqual(detail["actor_label"], "Sistema")
        self.assertIsNone(detail["before"])
        self.assertEqual(detail["after"]["id"], self.asset_id)
        self.assertIsNone(self.query.get_event(99999999))

    def test_edit_and_partial_retirement_snapshots(self):
        with transaction(self.path) as db:
            before = snapshot(db, self.asset_id)
            db.execute("UPDATE assets SET cantidad=4,detalle_baja=? WHERE id=?", ("Una unidad dañada", self.asset_id))
            after = snapshot(db, self.asset_id)
            event = HistoryEvent("asset.retired_partial", "asset", self.asset_id, after["codigo"], after, before,
                                 reason_code="Daño irreparable", reason_text="Una unidad dañada", quantity_delta=-1,
                                 effective_on="2026-12-01")
            context = OperationContext.create(QA_ACTOR, "asset.retire", {"id": self.asset_id, "cantidad": 1})
            result = self.writer.append(db, context, [event])
        detail = self.query.get_event(result.event_ids[0])
        self.assertEqual((detail["before"]["cantidad"], detail["after"]["cantidad"], detail["quantity_delta"]), (5, 4, -1))
        self.assertEqual(detail["actor_label"], "QA\\Operador")

    def test_idempotent_replay_and_preflight(self):
        context = initial_context()
        first = self.record_initial(context)
        with transaction(self.path) as db:
            replay = self.writer.find_operation(db, replace(context, recorded_at=context.recorded_at + timedelta(minutes=1)))
            self.assertTrue(replay.replayed)
            second = self.writer.append(db, context, [initial_event(db, self.asset_id)])
        self.assertEqual(first.event_ids, second.event_ids)
        self.assertEqual(self.counts(), (1, 1))

    def test_same_request_id_with_different_payload_or_request_is_rejected(self):
        context = initial_context()
        self.record_initial(context)
        with self.assertRaises(HistoryConflictError):
            self.record_initial(context, reason_text="Datos diferentes")
        changed = replace(context, request_digest="1" * 64)
        with self.assertRaises(HistoryConflictError):
            self.record_initial(changed)
        self.assertEqual(self.counts(), (1, 1))

    def test_two_connections_same_request_only_one_operation(self):
        context = initial_context()
        barrier = threading.Barrier(2)
        results, errors = [], []
        def task():
            try:
                barrier.wait(timeout=3)
                with transaction(self.path, timeout=3) as db:
                    results.append(self.writer.append(db, context, [initial_event(db, self.asset_id)]))
            except BaseException as error:
                errors.append(error)
        workers = [threading.Thread(target=task) for _ in range(2)]
        for worker in workers: worker.start()
        for worker in workers: worker.join(timeout=5)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertEqual(errors, [])
        self.assertEqual(sorted(r.replayed for r in results), [False, True])
        self.assertEqual(self.counts(), (1, 1))

    def test_outer_rollback_includes_business_and_history(self):
        with self.assertRaisesRegex(RuntimeError, "fallo QA"):
            with transaction(self.path) as db:
                db.execute("UPDATE assets SET descripcion='Cambio temporal' WHERE id=?", (self.asset_id,))
                self.writer.append(db, initial_context(), [initial_event(db, self.asset_id)])
                raise RuntimeError("fallo QA antes del commit")
        self.assertEqual(self.counts(), (0, 0))
        with connection(self.path, readonly=True) as db:
            self.assertEqual(snapshot(db, self.asset_id)["descripcion"], "Activo QA")

    def test_write_failure_rolls_back_business_and_header(self):
        with self.assertRaises(HistoryStorageError):
            with transaction(self.path) as db:
                db.execute("UPDATE assets SET descripcion='Temporal' WHERE id=?", (self.asset_id,))
                def deny_event(action, table, *_):
                    return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_INSERT and table == "history_events" else sqlite3.SQLITE_OK
                db.set_authorizer(deny_event)
                self.writer.append(db, initial_context(), [initial_event(db, self.asset_id)])
        self.assertEqual(self.counts(), (0, 0))
        with connection(self.path, readonly=True) as db:
            self.assertEqual(snapshot(db, self.asset_id)["descripcion"], "Activo QA")

    def test_no_partial_event_batch_when_later_reference_is_invalid(self):
        with transaction(self.path) as db:
            first = initial_event(db, self.asset_id)
            second = replace(first, asset_id=99999999, after={**first.after, "id": 99999999})
            with self.assertRaises(HistoryValidationError):
                self.writer.append(db, initial_context(), [first, second])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history_operations").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history_events").fetchone()[0], 0)
        self.assertEqual(self.counts(), (0, 0))

    def test_busy_database_gives_bounded_error_then_recovers(self):
        started = time.perf_counter()
        with transaction(self.path) as blocker:
            with self.assertRaises(HistoryBusyError):
                with transaction(self.path, timeout=.05):
                    self.fail("Se obtuvo una segunda escritura bloqueada")
        self.assertLess(time.perf_counter() - started, 2)
        self.assertEqual(self.counts(), (0, 0))
        self.record_initial()

    def test_readonly_write_is_rejected_without_partial_data(self):
        with connection(self.path, readonly=True) as db:
            db.execute("BEGIN")
            with self.assertRaises(HistoryStorageError):
                self.writer.append(db, initial_context(), [initial_event(db, self.asset_id)])
        self.assertEqual(self.counts(), (0, 0))

    def test_disk_full_simulated_by_sqlite_page_limit(self):
        with self.assertRaises(HistoryStorageError) as captured:
            with connection(self.path) as db:
                pages = db.execute("PRAGMA page_count").fetchone()[0]
                db.execute(f"PRAGMA max_page_count={pages}")
                db.execute("BEGIN IMMEDIATE")
                db.execute("UPDATE assets SET descripcion='Temporal' WHERE id=?", (self.asset_id,))
                self.writer.append(db, initial_context(), [replace(initial_event(db, self.asset_id), reason_text="X" * 900000)])
        cause = captured.exception.__cause__
        self.assertEqual(getattr(cause, "sqlite_errorcode", None), sqlite3.SQLITE_FULL)
        self.assertEqual(self.counts(), (0, 0))
        with connection(self.path, readonly=True) as db:
            self.assertEqual(snapshot(db, self.asset_id)["descripcion"], "Activo QA")

    def test_no_transaction_or_foreign_keys_rejected(self):
        with connection(self.path) as db:
            event = initial_event(db, self.asset_id)
            with self.assertRaises(HistoryValidationError):
                self.writer.append(db, initial_context(), [event])
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("BEGIN")
            with self.assertRaises(HistoryValidationError):
                self.writer.append(db, initial_context(), [event])

    def test_writer_never_commits_callers_transaction(self):
        with connection(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            self.writer.append(db, initial_context(), [initial_event(db, self.asset_id)])
            self.assertTrue(db.in_transaction)
            self.assertEqual(self.counts(), (0, 0))
            db.rollback()
        self.assertEqual(self.counts(), (0, 0))

    def test_failure_at_commit_rolls_back_all_changes(self):
        with transaction(self.path) as db:
            db.execute("CREATE TABLE test_deferred_failure (asset_id INTEGER REFERENCES assets(id) DEFERRABLE INITIALLY DEFERRED)")
        with self.assertRaises(HistoryStorageError):
            with transaction(self.path) as db:
                db.execute("UPDATE assets SET descripcion='Temporal' WHERE id=?", (self.asset_id,))
                self.writer.append(db, initial_context(), [initial_event(db, self.asset_id)])
                db.execute("INSERT INTO test_deferred_failure VALUES (99999999)")
        self.assertEqual(self.counts(), (0, 0))
        with connection(self.path, readonly=True) as db:
            self.assertEqual(snapshot(db, self.asset_id)["descripcion"], "Activo QA")

    def test_closed_and_interrupted_connection_errors_are_controlled(self):
        with connection(self.path) as db:
            event = initial_event(db, self.asset_id)
        with self.assertRaises(HistoryStorageError):
            self.writer.append(db, initial_context(), [event])
        with transaction(self.path) as db:
            called = []
            def interrupt_once():
                called.append(True)
                return 1 if len(called) == 1 else 0
            db.set_progress_handler(interrupt_once, 1)
            with self.assertRaises(HistoryStorageError):
                self.writer.append(db, initial_context(), [event])
            db.set_progress_handler(None, 0)
        self.assertEqual(self.counts(), (0, 0))

    def test_forged_after_snapshot_and_bad_delta_rejected(self):
        with transaction(self.path) as db:
            event = initial_event(db, self.asset_id)
            with self.assertRaises(HistoryValidationError):
                self.writer.append(db, initial_context(), [replace(event, after={**event.after, "descripcion": "No existe este cambio"})])
            before = dict(event.after)
            db.execute("UPDATE assets SET cantidad=4 WHERE id=?", (self.asset_id,))
            bad = HistoryEvent("asset.retired_partial", "asset", self.asset_id, event.entity_code, snapshot(db, self.asset_id), before, quantity_delta=0)
            with self.assertRaises(HistoryValidationError):
                self.writer.append(db, OperationContext.create(QA_ACTOR, "asset.retire", {}), [bad])
            db.rollback()
        self.assertEqual(self.counts(), (0, 0))

    def test_nontext_catalog_inputs_are_controlled(self):
        with transaction(self.path) as db:
            event = initial_event(db, self.asset_id)
            for bad in (replace(event, event_type=[]), replace(event, entity_kind={})):
                with self.assertRaises(HistoryValidationError):
                    self.writer.append(db, initial_context(), [bad])
            for ctx in (replace(initial_context(), operation_type=[]), replace(initial_context(), correlation_id=False)):
                with self.assertRaises(HistoryValidationError):
                    self.writer.append(db, ctx, [event])
        with self.assertRaises(HistoryValidationError):
            self.query.list_events(HistoryFilter(event_type=[]))

    def test_sql_input_is_stored_as_data_and_exact_filter_is_safe(self):
        malicious = "QA'; DROP TABLE assets;--"
        result = self.record_initial(reason_text=malicious)
        self.assertEqual(self.query.get_event(result.event_ids[0])["reason_text"], malicious)
        self.assertEqual(self.query.list_events(HistoryFilter(code=malicious)).items, ())
        with connection(self.path, readonly=True) as db:
            self.assertGreater(db.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 0)

    def test_unicode_and_long_observations_are_not_truncated(self):
        value = "Revisión: ñ, á, 📦\n" * 10000
        with transaction(self.path) as db:
            db.execute("UPDATE assets SET observaciones=? WHERE id=?", (value, self.asset_id))
            result = self.writer.append(db, initial_context(), [initial_event(db, self.asset_id)])
        self.assertEqual(self.query.get_event(result.event_ids[0])["after"]["observaciones"], value)

    def test_invalid_inputs_rejected_before_writing(self):
        with transaction(self.path) as db:
            original = initial_event(db, self.asset_id)
            cases = [replace(original, asset_id=True), replace(original, asset_id=-1),
                     replace(original, event_type="asset'; DROP TABLE assets;--"),
                     replace(original, loan_id=1), replace(original, payload_version=2),
                     replace(original, effective_on="2026-02-30"), replace(original, reason_text=" "),
                     replace(original, after={**original.after, "password": "secret"}),
                     replace(original, after={**original.after, "cantidad": True}),
                     replace(original, after={**original.after, "descripcion": ["unsupported"]}),
                     replace(original, after={**original.after, "codigo": "OTRO"}),
                     replace(original, quantity_delta=1)]
            for event in cases:
                with self.subTest(event_type=event.event_type):
                    with self.assertRaises(HistoryValidationError):
                        self.writer.append(db, initial_context(), [event])
            for events in ([], [original, original], "event", [object()]):
                with self.assertRaises(HistoryValidationError):
                    self.writer.append(db, initial_context(), events)
        self.assertEqual(self.counts(), (0, 0))

    def test_actor_origin_and_time_validation(self):
        base = initial_context()
        for ctx in (replace(base, actor=QA_ACTOR), replace(base, operation_id="bad"),
                    replace(base, origin="external"), replace(base, request_digest="invalid"),
                    replace(base, recorded_at=datetime(2026, 12, 1)),
                    replace(base, actor=replace(Actor.system(), label="Usuario"))):
            with self.assertRaises(HistoryValidationError):
                self.record_initial(ctx)
        with self.assertRaises(HistoryValidationError):
            OperationContext.create(QA_ACTOR, "loan.overdue", {}).record()

    def test_payload_nan_unsupported_recursion_size_and_bad_unicode(self):
        cyclic = []; cyclic.append(cyclic)
        for value in (float("nan"), object(), cyclic, "x" * (3 * 1024 * 1024), "\ud800"):
            with self.assertRaises(HistoryValidationError):
                canonical_json(value)

    def test_invalid_filters_and_pagination(self):
        for value in (0, -1, 101, True, 2.5, "25"):
            with self.assertRaises(HistoryValidationError):
                self.query.list_events(HistoryFilter(limit=value))
        for filters in (HistoryFilter(module="';delete"), HistoryFilter(event_type="bad"),
                        HistoryFilter(asset_id="1 OR 1=1"), HistoryFilter(operation_id="bad"),
                        HistoryFilter(from_utc=datetime(2026,12,1)),
                        HistoryFilter(from_utc=datetime(2026,12,2,tzinfo=timezone.utc), until_utc=datetime(2026,12,1,tzinfo=timezone.utc))):
            with self.assertRaises(HistoryValidationError):
                self.query.list_events(filters)
        for _ in range(7): self.record_initial()
        ids, cursor = [], None
        while True:
            page = self.query.list_events(HistoryFilter(limit=3, before_event_id=cursor))
            ids += [item["event_id"] for item in page.items]
            cursor = page.next_before_id
            if cursor is None: break
        self.assertEqual(len(ids), 7)
        self.assertEqual(len(set(ids)), 7)
        self.assertEqual(ids, sorted(ids, reverse=True))

    def test_filters_boundaries_and_queries_never_modify_data(self):
        start = datetime(2026,12,1,5,tzinfo=timezone.utc)
        context = initial_context(recorded_at=start)
        self.record_initial(context)
        yes = HistoryFilter(asset_id=self.asset_id, code="QA-HISTORY-001", module="inventario", event_type="entity.initial_snapshot", actor_id="elcarriel:system", operation_id=context.operation_id, from_utc=start, until_utc=start+timedelta(days=1))
        with connection(self.path, readonly=True) as db:
            before = business_fingerprint(db)
        self.assertEqual(len(self.query.list_events(yes).items), 1)
        self.assertEqual(self.query.list_events(HistoryFilter(until_utc=start)).items, ())
        self.assertEqual(self.query.list_events(HistoryFilter(from_utc=start+timedelta(microseconds=1))).items, ())
        with connection(self.path, readonly=True) as db:
            self.assertEqual(before, business_fingerprint(db))

    def test_direct_sql_immutability_and_replacement(self):
        result = self.record_initial()
        with transaction(self.path) as db:
            for table in ("history_events", "history_operations", "history_schema_migrations"):
                for sql in (f"DELETE FROM {table}", f"UPDATE {table} SET " + {"history_events":"reason_text='X'", "history_operations":"actor_label='X'", "history_schema_migrations":"checksum='X'"}[table], f"INSERT OR REPLACE INTO {table} SELECT * FROM {table}"):
                    with self.subTest(sql=sql):
                        with self.assertRaises(sqlite3.IntegrityError):
                            db.execute(sql)
            self.assertEqual(self.counts(), (1, 1))
        self.assertIsNotNone(self.query.get_event(result.event_ids[0]))

    def test_asset_parent_delete_restricted(self):
        self.record_initial()
        with transaction(self.path) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM assets WHERE id=?", (self.asset_id,))

    def test_replace_protection_without_recursive_triggers(self):
        self.record_initial()
        with transaction(self.path) as db:
            db.execute("PRAGMA recursive_triggers=OFF")
            for table in ("history_events", "history_operations", "history_schema_migrations"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(f"INSERT OR REPLACE INTO {table} SELECT * FROM {table}")

    def test_existing_database_initialization_remains_compatible(self):
        import database as module
        self.record_initial()
        with connection(self.path, readonly=True) as db:
            before = business_fingerprint(db)
        with patch.object(module, "DATABASE_PATH", self.path):
            module.initialize_database()
            module.initialize_database()
        with connection(self.path, readonly=True) as db:
            self.assertEqual(before, business_fingerprint(db))
            verify_schema(db)
        self.assertEqual(self.counts(), (1, 1))

    def test_direct_sql_missing_operation_and_invalid_asset_are_rejected(self):
        with transaction(self.path) as db:
            record = initial_event(db, self.asset_id).record()
            record.update(operation_id=str(uuid4()), sequence=1, recorded_at_utc="2026-12-01T05:00:00.000000Z", actor_id="elcarriel:system")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(EVENT_INSERT, tuple(record[key] for key in EVENT_COLUMNS))
            ctx = initial_context().record()
            ctx.update(payload_digest="0"*64, event_count=1)
            db.execute(OPERATION_INSERT, tuple(ctx[key] for key in OPERATION_COLUMNS))
            record["operation_id"] = ctx["operation_id"]
            record["recorded_at_utc"] = ctx["recorded_at_utc"]
            record["asset_id"] = 9999999
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(EVENT_INSERT, tuple(record[key] for key in EVENT_COLUMNS))
            db.rollback()

    def test_valid_assignment_and_loan_links_and_invalid_other_asset(self):
        with transaction(self.path) as db:
            other_asset = create_asset(db, "QA-HISTORY-002")
            assignment = db.execute("""INSERT INTO assignments(codigo,asset_id,responsable,cantidad,fecha_asignacion,estado)
                VALUES ('QA-ASG',?,'QA',1,'2026-12-01','Activa')""", (self.asset_id,)).lastrowid
            loan = db.execute("""INSERT INTO loans(codigo,asset_id,responsable,persona_entrega,cantidad,estado_equipo_salida,fecha_prestamo,fecha_vencimiento,estado)
                VALUES ('QA-PRE',?,'QA','QA',1,'Operativo','2026-12-01','2026-12-02','Activo')""", (other_asset,)).lastrowid
            asg = dict(db.execute("SELECT * FROM assignments WHERE id=?", (assignment,)).fetchone())
            pre = dict(db.execute("SELECT * FROM loans WHERE id=?", (loan,)).fetchone())
            events = [HistoryEvent("entity.initial_snapshot", "assignment", self.asset_id, "QA-ASG", asg, assignment_id=assignment),
                      HistoryEvent("entity.initial_snapshot", "loan", other_asset, "QA-PRE", pre, loan_id=loan)]
            result = self.writer.append(db, initial_context(), events)
            self.assertEqual(len(result.event_ids), 2)
            for good in events:
                bad = replace(good, asset_id=other_asset if good.asset_id == self.asset_id else self.asset_id)
                with self.assertRaises((HistoryStorageError, HistoryValidationError)):
                    self.writer.append(db, initial_context(), [bad])
        self.assertEqual(self.counts(), (1, 2))

    def test_invalid_sql_entity_link_with_real_existing_ids(self):
        with transaction(self.path) as db:
            other = create_asset(db, "QA-OTHER")
            assignment = db.execute("INSERT INTO assignments(codigo,asset_id,responsable,cantidad,fecha_asignacion,estado) VALUES ('QA-LINK',?,'QA',1,'2026-12-01','Activa')", (self.asset_id,)).lastrowid
            ctx = initial_context().record(); ctx.update(payload_digest="0"*64, event_count=1)
            db.execute(OPERATION_INSERT, tuple(ctx[k] for k in OPERATION_COLUMNS))
            data = dict(db.execute("SELECT * FROM assignments WHERE id=?", (assignment,)).fetchone()); data["asset_id"] = other
            event = HistoryEvent("entity.initial_snapshot", "assignment", other, "QA-LINK", data, assignment_id=assignment).record()
            event.update(operation_id=ctx["operation_id"], sequence=1, recorded_at_utc=ctx["recorded_at_utc"], actor_id=ctx["actor_id"])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(EVENT_INSERT, tuple(event[k] for k in EVENT_COLUMNS))
            db.rollback()

    def test_recovery_backup_including_history(self):
        self.record_initial()
        restored = Path(self.temp.name) / "restored.db"
        copy_database(self.path, restored)
        with connection(restored, readonly=True) as db:
            verify_schema(db)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(HistoryQueryService(restored).list_events(), self.query.list_events())

    def test_indexed_metadata_cannot_differ_from_operation(self):
        with transaction(self.path) as db:
            ctx = initial_context().record(); ctx.update(payload_digest="0"*64, event_count=1)
            db.execute(OPERATION_INSERT, tuple(ctx[k] for k in OPERATION_COLUMNS))
            event = initial_event(db, self.asset_id).record()
            event.update(operation_id=ctx["operation_id"], sequence=1, recorded_at_utc=ctx["recorded_at_utc"], actor_id="OTRO")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(EVENT_INSERT, tuple(event[k] for k in EVENT_COLUMNS))
            event.update(actor_id=ctx["actor_id"], recorded_at_utc="2000-01-01T00:00:00.000000Z")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(EVENT_INSERT, tuple(event[k] for k in EVENT_COLUMNS))
            db.rollback()

    def test_missing_path_does_not_create_a_database(self):
        path = Path(self.temp.name) / "missing.db"
        with self.assertRaises(HistoryStorageError):
            HistoryQueryService(path).list_events()
        self.assertFalse(path.exists())

    @unittest.skipUnless(os.name == "nt", "Identidad de Windows")
    def test_windows_identity_uses_os_api(self):
        actor = WindowsActorProvider().current()
        self.assertEqual(actor.kind, "windows")
        self.assertEqual(actor.source, "Windows.GetUserNameExW")
        self.assertTrue(actor.identifier)

    def test_windows_identity_failure_is_explicit(self):
        with patch("services.history_actor_service.os.name", "posix"):
            with self.assertRaises(HistoryValidationError):
                WindowsActorProvider().current()


if __name__ == "__main__":
    unittest.main(verbosity=2)
