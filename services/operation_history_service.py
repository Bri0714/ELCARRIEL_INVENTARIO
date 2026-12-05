"""Historial de asignaciones/préstamos en la transacción de la operación."""

from datetime import date, timedelta
import json

from history_errors import HistoryStorageError, HistoryValidationError
from history_models import Actor, HistoryEvent, OperationContext, integer
from services.asset_history_service import AssetHistoryService, asset_history_transaction
from services.history_service import HistoryWriter


TABLES = {'assignment': 'assignments', 'loan': 'loans'}


def initialize_operation_history():
    """Foto inicial honesta e idempotente; requiere el núcleo ya preparado.

    No modifica operaciones ni inventario. Ambos tipos se capturan juntos.
    """
    writer = HistoryWriter()
    counts = {}
    with asset_history_transaction() as db:
        for kind, table in TABLES.items():
            reference = kind + '_id'
            cursor = db.execute(f"""SELECT t.* FROM {table} t WHERE NOT EXISTS (
                SELECT 1 FROM history_events e WHERE e.{reference}=t.id AND e.entity_kind=?
            ) ORDER BY t.id""", (kind,))
            counts[kind] = 0
            while batch := cursor.fetchmany(500):
                events = []
                for row in batch:
                    data = dict(row)
                    events.append(HistoryEvent(
                        'entity.initial_snapshot', kind, data['asset_id'], data['codigo'], data,
                        **{reference: data['id']},
                        reason_text='Estado inicial al activar Historial de operaciones; no reconstruye hechos pasados.',
                    ))
                context = OperationContext.create(Actor.system(), 'initial_snapshot',
                    {kind: [row['id'] for row in batch]}, origin='initial_snapshot')
                writer.append(db, context, events)
                counts[kind] += len(events)
    return counts


class OperationHistoryService:
    def __init__(self, writer=None, actor_provider=None):
        self.assets = AssetHistoryService(writer, actor_provider)
        self.writer = self.assets.writer

    def operation(self, operation_type, request, operation_id=None):
        return self.assets.operation(operation_type, request, operation_id)

    @staticmethod
    def snapshot(db, kind, identifier):
        if kind not in TABLES:
            raise HistoryValidationError('El tipo de operación no es válido.')
        integer(identifier, 'Identificador')
        row = db.execute(f'SELECT * FROM {TABLES[kind]} WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise ValueError('La operación ya no existe. Actualiza la tabla.')
        return dict(row)

    @staticmethod
    def replay(db, context, kind):
        row = db.execute('''SELECT after_json FROM history_events
            WHERE operation_id=? AND entity_kind=? ORDER BY sequence LIMIT 1''',
            (context.operation_id, kind)).fetchone()
        if row is None:
            raise HistoryStorageError('No se pudo recuperar la operación registrada. Contacta a Sistemas.')
        return json.loads(row[0])

    @staticmethod
    def entity_event(event_type, kind, before, after, *, effective_on=None, reason_text=None):
        return HistoryEvent(event_type, kind, after['asset_id'], after['codigo'], after,
            before=before, **{kind + '_id': after['id']}, effective_on=effective_on,
            reason_text=reason_text)

    def record(self, db, context, event_type, kind, before, after, *, assets_before=(),
               effective_on=None, reason_text=None):
        if before == after:
            return  # No crear hechos para un guardado sin cambios.
        effective_on = effective_on or date.today().isoformat()
        events = [self.entity_event(event_type, kind, before, after,
                                   effective_on=effective_on, reason_text=reason_text)]
        seen = set()
        for previous in assets_before:
            if previous['id'] in seen:
                continue
            seen.add(previous['id'])
            current = self.assets.asset_snapshot(db, previous['id'])
            if previous != current:
                events.append(self.assets.asset_event(
                    'asset.updated_by_assignment' if kind == 'assignment' else 'asset.updated_by_loan',
                    previous, current, effective_on=effective_on, reason_text=reason_text,
                ))
        return self.writer.append(db, context, events)

    def record_overdue(self, db, previous_rows):
        """Una transición Activo→Vencido, actor Sistema y fecha efectiva del día siguiente."""
        events = []
        for previous in previous_rows:
            after = dict(previous, estado='Vencido')
            effective = (date.fromisoformat(previous['fecha_vencimiento']) + timedelta(days=1)).isoformat()
            events.append(self.entity_event('loan.overdue', 'loan', previous, after,
                effective_on=effective, reason_text='Se superó la fecha prevista de devolución.'))
        context = OperationContext.create(Actor.system(), 'loan.overdue',
            {'loans': [[row['id'], row['fecha_vencimiento']] for row in previous_rows]}, origin='automatic')
        return self.writer.append(db, context, events)
