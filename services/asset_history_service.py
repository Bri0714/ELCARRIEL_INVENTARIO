"""Auditoría de Activos; comparte la transacción y nunca confirma por separado."""

from contextlib import contextmanager
from datetime import date
import json
import sqlite3

from database import get_connection
from history_errors import HistoryStorageError, storage_error
from history_models import Actor, HistoryEvent, OperationContext
from migrations.history_v1 import migrate
from services.history_actor_service import WindowsActorProvider
from services.history_service import HistoryWriter


@contextmanager
def asset_history_transaction():
    """Espera acotada; un fallo de negocio, auditoría o commit revierte todo."""
    try:
        with get_connection() as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA recursive_triggers=ON")
            db.execute("PRAGMA busy_timeout=250")
            db.execute("BEGIN IMMEDIATE")
            yield db
    except sqlite3.Error as error:
        raise storage_error(error) from error


def initialize_asset_history():
    """Migración y foto inicial idempotentes, antes de habilitar las operaciones.

    Conserva las tablas de negocio. No reconstruye altas ni fechas pasadas.
    Los activos que ya tienen eventos no reciben otra foto en cada inicio.
    """
    writer = HistoryWriter()
    captured = 0
    with asset_history_transaction() as db:
        migrate(db)
        rows = db.execute("""
            SELECT a.* FROM assets a WHERE NOT EXISTS (
                SELECT 1 FROM history_events e
                WHERE e.asset_id=a.id AND e.entity_kind='asset'
            ) ORDER BY a.id
        """)
        while batch := rows.fetchmany(500):
            events = []
            for row in batch:
                data = dict(row)
                events.append(HistoryEvent(
                    "entity.initial_snapshot", "asset", data["id"], data["codigo"], data,
                    reason_text="Estado inicial al activar Historial de Activos; no es un alta histórica.",
                ))
            operation = OperationContext.create(
                Actor.system(), "initial_snapshot", {"assets": [r["id"] for r in batch]},
                origin="initial_snapshot",
            )
            writer.append(db, operation, events)
            captured += len(events)
    return captured


class AssetHistoryService:
    def __init__(self, writer=None, actor_provider=None):
        self.writer = writer if writer is not None else HistoryWriter()
        self.actor_provider = actor_provider if actor_provider is not None else WindowsActorProvider()

    @contextmanager
    def operation(self, operation_type, request, operation_id=None):
        options = {} if operation_id is None else {"operation_id": operation_id}
        context = OperationContext.create(self.actor_provider.current(), operation_type, request, **options)
        context.record()  # Validar antes de bloquear la base.
        with asset_history_transaction() as db:
            previous = self.writer.find_operation(db, context)
            yield db, context, previous

    @staticmethod
    def asset_snapshot(db, asset_id):
        row = db.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
        if row is None:
            raise ValueError("El activo ya no existe.")
        return dict(row)

    @staticmethod
    def replay_asset(db, context):
        row = db.execute("""SELECT after_json FROM history_events
            WHERE operation_id=? AND entity_kind='asset' ORDER BY event_id LIMIT 1""",
            (context.operation_id,)).fetchone()
        if row is None:
            raise HistoryStorageError("No se pudo recuperar la operación registrada. Contacta a Sistemas.")
        return json.loads(row[0])

    @staticmethod
    def asset_event(event_type, before, after, *, effective_on=None, **kwargs):
        return HistoryEvent(
            event_type, "asset", after["id"], after["codigo"], after, before=before,
            effective_on=effective_on if effective_on is not None else date.today().isoformat(),
            quantity_delta=after["cantidad"] - (before["cantidad"] if before else 0), **kwargs,
        )

    def record_asset(self, db, context, event_type, before, after, **kwargs):
        if before == after:
            return  # Guardar sin cambios conserva el comportamiento y no inventa eventos.
        return self.writer.append(db, context, [self.asset_event(event_type, before, after, **kwargs)])
