# fix: reubicar Historial por capas conservando sus reglas y transacciones.
"""Migración aditiva V1. Nunca ejecuta executescript ni confirma al llamador."""

import hashlib
import re
import sqlite3
from datetime import datetime, timezone

from repositories.history_connection import atomic_append, require_transaction
from history_errors import HistorySchemaError, storage_error
from history_models import EVENT_KINDS, OPERATION_EVENTS


VERSION = 1


def _literals(values):
    # Catálogos constantes del módulo, nunca nombres o valores suministrados por usuarios.
    return ",".join("'" + value + "'" for value in sorted(values))


SCHEMA = {
    "history_schema_migrations": """CREATE TABLE history_schema_migrations (
        version INTEGER PRIMARY KEY CHECK(version>0),
        checksum TEXT NOT NULL CHECK(length(checksum)=64),
        installed_at_utc TEXT NOT NULL
    )""",
    "history_operations": f"""CREATE TABLE history_operations (
        operation_id TEXT PRIMARY KEY NOT NULL CHECK(length(operation_id)=36),
        correlation_id TEXT NOT NULL CHECK(length(correlation_id)=36),
        operation_type TEXT NOT NULL CHECK(operation_type IN ({_literals(OPERATION_EVENTS)})),
        recorded_at_utc TEXT NOT NULL CHECK(length(recorded_at_utc)=27 AND substr(recorded_at_utc,-1)='Z'),
        actor_kind TEXT NOT NULL CHECK(actor_kind IN ('windows','system')),
        actor_id TEXT NOT NULL CHECK(length(trim(actor_id)) BETWEEN 1 AND 512),
        actor_label TEXT NOT NULL CHECK(length(trim(actor_label)) BETWEEN 1 AND 512),
        actor_source TEXT NOT NULL CHECK(length(trim(actor_source)) BETWEEN 1 AND 512),
        origin TEXT NOT NULL CHECK(origin IN ('manual','automatic','initial_snapshot')),
        request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
        payload_digest TEXT NOT NULL CHECK(length(payload_digest)=64),
        event_count INTEGER NOT NULL CHECK(typeof(event_count)='integer' AND event_count BETWEEN 1 AND 1000),
        CHECK((origin='manual')=(actor_kind='windows')),
        CHECK((origin='initial_snapshot')=(operation_type='initial_snapshot')),
        CHECK(operation_type<>'loan.overdue' OR origin='automatic'),
        CHECK(actor_kind<>'system' OR (actor_id='elcarriel:system' AND actor_label='Sistema' AND actor_source='application'))
    )""",
    "history_events": f"""CREATE TABLE history_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        operation_id TEXT NOT NULL REFERENCES history_operations(operation_id) ON DELETE RESTRICT,
        sequence INTEGER NOT NULL CHECK(typeof(sequence)='integer' AND sequence>0),
        recorded_at_utc TEXT NOT NULL CHECK(length(recorded_at_utc)=27 AND substr(recorded_at_utc,-1)='Z'),
        actor_id TEXT NOT NULL CHECK(length(trim(actor_id)) BETWEEN 1 AND 512),
        module TEXT NOT NULL CHECK(module IN ('inventario','asignaciones','prestamos')),
        event_type TEXT NOT NULL CHECK(event_type IN ({_literals(EVENT_KINDS)})),
        entity_kind TEXT NOT NULL CHECK(entity_kind IN ('asset','assignment','loan')),
        asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE RESTRICT CHECK(typeof(asset_id)='integer' AND asset_id>0),
        assignment_id INTEGER REFERENCES assignments(id) ON DELETE RESTRICT,
        loan_id INTEGER REFERENCES loans(id) ON DELETE RESTRICT,
        entity_code_snapshot TEXT NOT NULL CHECK(length(trim(entity_code_snapshot)) BETWEEN 1 AND 512),
        effective_on TEXT CHECK(effective_on IS NULL OR (length(effective_on)=10 AND date(effective_on,'+0 days') IS NOT NULL AND date(effective_on,'+0 days')=effective_on)),
        reason_code TEXT,
        reason_text TEXT,
        quantity_delta INTEGER NOT NULL CHECK(typeof(quantity_delta)='integer'),
        before_json TEXT CHECK(before_json IS NULL OR (json_valid(before_json) AND json_type(before_json)='object')),
        after_json TEXT NOT NULL CHECK(json_valid(after_json) AND json_type(after_json)='object'),
        payload_version INTEGER NOT NULL CHECK(payload_version=1),
        UNIQUE(operation_id,sequence),
        CHECK((entity_kind='assignment')=(assignment_id IS NOT NULL)),
        CHECK((entity_kind='loan')=(loan_id IS NOT NULL)),
        CHECK((entity_kind='asset' AND module='inventario') OR (entity_kind='assignment' AND module='asignaciones') OR (entity_kind='loan' AND module='prestamos')),
        CHECK(event_type='entity.initial_snapshot' OR substr(event_type,1,instr(event_type,'.')-1)=entity_kind),
        CHECK(entity_kind='asset' OR quantity_delta=0),
        CHECK(event_type<>'entity.initial_snapshot' OR (effective_on IS NULL AND quantity_delta=0 AND before_json IS NULL)),
        CHECK((event_type='entity.initial_snapshot' OR event_type IN ('asset.created','assignment.created','loan.created'))=(before_json IS NULL)),
        CHECK(json_type(after_json,'$.id') IS 'integer' AND json_extract(after_json,'$.id')=COALESCE(assignment_id,loan_id,asset_id)),
        CHECK(json_type(after_json,'$.codigo') IS 'text' AND json_extract(after_json,'$.codigo')=entity_code_snapshot),
        CHECK(json_type(after_json,'$.cantidad') IS 'integer' AND json_extract(after_json,'$.cantidad')>=0),
        CHECK(entity_kind='asset' OR (json_type(after_json,'$.asset_id') IS 'integer' AND json_extract(after_json,'$.asset_id')=asset_id)),
        CHECK(entity_kind<>'asset' OR event_type='entity.initial_snapshot' OR quantity_delta=json_extract(after_json,'$.cantidad')-COALESCE(json_extract(before_json,'$.cantidad'),0))
    )""",
    # fix: filtrar metadatos indexados antes de consultar detalles; evita ordenar uniones masivas.
    "history_idx_event_date": "CREATE INDEX history_idx_event_date ON history_events(recorded_at_utc,event_id)",
    "history_idx_event_actor": "CREATE INDEX history_idx_event_actor ON history_events(actor_id,event_id)",
    "history_idx_asset": "CREATE INDEX history_idx_asset ON history_events(asset_id,event_id)",
    "history_idx_assignment": "CREATE INDEX history_idx_assignment ON history_events(assignment_id,event_id) WHERE assignment_id IS NOT NULL",
    "history_idx_loan": "CREATE INDEX history_idx_loan ON history_events(loan_id,event_id) WHERE loan_id IS NOT NULL",
    "history_idx_code": "CREATE INDEX history_idx_code ON history_events(entity_code_snapshot,event_id)",
    "history_idx_module": "CREATE INDEX history_idx_module ON history_events(module,event_id)",
    "history_idx_event_type": "CREATE INDEX history_idx_event_type ON history_events(event_type,event_id)",
    "history_event_links": """CREATE TRIGGER history_event_links BEFORE INSERT ON history_events BEGIN
        SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM history_operations WHERE operation_id=NEW.operation_id AND NEW.sequence<=event_count)
            THEN RAISE(ABORT,'history: invalid operation or sequence') END;
        SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM history_operations WHERE operation_id=NEW.operation_id
            AND recorded_at_utc=NEW.recorded_at_utc AND actor_id=NEW.actor_id)
            THEN RAISE(ABORT,'history: inconsistent indexed metadata') END;
        SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM assets WHERE id=NEW.asset_id)
            THEN RAISE(ABORT,'history: invalid asset') END;
        SELECT CASE WHEN NEW.assignment_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM assignments WHERE id=NEW.assignment_id AND asset_id=NEW.asset_id)
            THEN RAISE(ABORT,'history: invalid assignment asset') END;
        SELECT CASE WHEN NEW.loan_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM loans WHERE id=NEW.loan_id AND asset_id=NEW.asset_id)
            THEN RAISE(ABORT,'history: invalid loan asset') END;
        SELECT CASE WHEN EXISTS(SELECT 1 FROM history_events WHERE event_id=NEW.event_id OR (operation_id=NEW.operation_id AND sequence=NEW.sequence))
            THEN RAISE(ABORT,'history: immutable event') END;
    END""",
    "history_operation_no_replace": """CREATE TRIGGER history_operation_no_replace BEFORE INSERT ON history_operations
        WHEN EXISTS(SELECT 1 FROM history_operations WHERE operation_id=NEW.operation_id)
        BEGIN SELECT RAISE(ABORT,'history: immutable operation'); END""",
    "history_migration_no_replace": """CREATE TRIGGER history_migration_no_replace BEFORE INSERT ON history_schema_migrations
        WHEN EXISTS(SELECT 1 FROM history_schema_migrations WHERE version=NEW.version)
        BEGIN SELECT RAISE(ABORT,'history: immutable version'); END""",
}
# fix: mantener el catálogo de relaciones operación/evento también ante SQL directo.
_operation_match = " OR ".join(
    f"(operation_type='{operation}' AND NEW.event_type IN ({_literals(events)}))"
    for operation, events in OPERATION_EVENTS.items()
)
SCHEMA["history_event_operation_type"] = f"""CREATE TRIGGER history_event_operation_type BEFORE INSERT ON history_events BEGIN
    SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM history_operations WHERE operation_id=NEW.operation_id AND ({_operation_match}))
        THEN RAISE(ABORT,'history: incompatible operation event') END;
END"""
for _table in ("history_operations", "history_events", "history_schema_migrations"):
    for _action in ("UPDATE", "DELETE"):
        _name = _table + "_no_" + _action.lower()
        SCHEMA[_name] = f"CREATE TRIGGER {_name} BEFORE {_action} ON {_table} BEGIN SELECT RAISE(ABORT,'history: immutable record'); END"


def _normalize(sql):
    return re.sub(r"\s+", " ", sql).strip().rstrip(";")


CHECKSUM = hashlib.sha256("\n".join(_normalize(sql) for sql in SCHEMA.values()).encode()).hexdigest()


def _objects(db):
    return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE substr(name,1,8)='history_'"))


def verify_schema(db):
    objects = _objects(db)
    if set(objects) != set(SCHEMA) or any(_normalize(objects[name]) != _normalize(sql) for name, sql in SCHEMA.items()):
        raise HistorySchemaError("La estructura de Historial no coincide con la versión esperada. No se modificó automáticamente.")
    rows = [tuple(row) for row in db.execute("SELECT version,checksum FROM history_schema_migrations ORDER BY version")]
    if rows != [(VERSION, CHECKSUM)]:
        raise HistorySchemaError("La versión de Historial no es compatible con esta actualización.")


def migrate(db) -> bool:
    """Devuelve True si instala V1, False si ya estaba completa; el llamador confirma."""
    try:
        require_transaction(db)
        existing = _objects(db)
        if existing:
            verify_schema(db)
            return False
        for table, columns in {"assets": {"id", "codigo", "cantidad"}, "assignments": {"id", "asset_id"}, "loans": {"id", "asset_id"}}.items():
            actual = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            if not columns <= actual:
                raise HistorySchemaError("La base no contiene la estructura de inventario necesaria. No se realizó la actualización.")
        with atomic_append(db):
            for statement in SCHEMA.values():
                db.execute(statement)
            db.execute("INSERT INTO history_schema_migrations VALUES (?,?,?)",
                       (VERSION, CHECKSUM, datetime.now(timezone.utc).isoformat()))
            verify_schema(db)
        return True
    except sqlite3.Error as error:
        raise storage_error(error) from error
