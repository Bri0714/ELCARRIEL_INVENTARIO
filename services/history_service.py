# fix: reubicar Historial por capas conservando sus reglas y transacciones.
"""Escritura dentro de la transacción del negocio; consultas sin efectos laterales."""

from repositories.history_connection import connection, require_transaction
from history_errors import HistoryValidationError
from history_models import HistoryEvent, HistoryFilter, OperationContext, OPERATION_EVENTS, digest
from repositories.history_repository import HistoryRepository
from repositories.sqlite_history_repository import SQLiteHistoryRepository


class HistoryWriter:
    def __init__(self, repository: HistoryRepository | None = None):
        self.repository = repository or SQLiteHistoryRepository()

    def find_operation(self, db, operation: OperationContext):
        """Consultar ANTES de cambiar el negocio, en su misma transacción, al reintentar."""
        require_transaction(db)
        if not isinstance(operation, OperationContext):
            raise HistoryValidationError("La operación no es válida.")
        return self.repository.find_operation(db, operation.record())

    def append(self, db, operation: OperationContext, events):
        require_transaction(db)
        if not isinstance(operation, OperationContext):
            raise HistoryValidationError("La operación no es válida.")
        header = operation.record()
        if not isinstance(events, (tuple, list)) or not 1 <= len(events) <= 1000:
            raise HistoryValidationError("Una operación debe contener entre 1 y 1000 eventos.")
        records, entities = [], set()
        for event in events:
            if not isinstance(event, HistoryEvent):
                raise HistoryValidationError("La operación contiene un evento no válido.")
            record = event.record()
            if record["event_type"] not in OPERATION_EVENTS[operation.operation_type]:
                raise HistoryValidationError("El evento no corresponde a la operación.")
            identity = (event.entity_kind, event.assignment_id or event.loan_id or event.asset_id)
            if identity in entities:
                raise HistoryValidationError("La misma entidad aparece dos veces en la operación.")
            entities.add(identity)
            records.append(record)
        if all(r["event_type"] in ("asset.updated_by_assignment", "asset.updated_by_loan", "assignment.closed_by_retirement") for r in records):
            raise HistoryValidationError("Falta el evento principal de la operación.")
        # La huella por evento evita duplicar en memoria un lote con instantáneas grandes.
        payload_digest = digest([digest(record) for record in records])
        return self.repository.append(db, header, tuple(records), payload_digest)


class HistoryQueryService:
    def __init__(self, database_path, repository: HistoryRepository | None = None):
        self.database_path = database_path
        self.repository = repository or SQLiteHistoryRepository()

    def list_events(self, filters=HistoryFilter()):
        with connection(self.database_path, readonly=True) as db:
            return self.repository.list_events(db, filters)

    def get_event(self, event_id):
        with connection(self.database_path, readonly=True) as db:
            return self.repository.get_event(db, event_id)
