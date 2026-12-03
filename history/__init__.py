"""Núcleo de Historial. Importarlo no conecta ni modifica la base de datos."""

from .actors import ActorProvider, WindowsActorProvider
from .connections import connection, transaction
from .errors import (HistoryError, HistoryValidationError, HistoryConflictError,
                     HistoryStorageError, HistoryBusyError, HistorySchemaError)
from .migrations import migrate, verify_schema
from .models import Actor, OperationContext, HistoryEvent, HistoryFilter, AppendResult, HistoryPage
from .repository import HistoryRepository, SQLiteHistoryRepository
from .service import HistoryWriter, HistoryQueryService

__all__ = ["ActorProvider", "WindowsActorProvider", "connection", "transaction", "HistoryError",
           "HistoryValidationError", "HistoryConflictError", "HistoryStorageError", "HistoryBusyError",
           "HistorySchemaError", "migrate", "verify_schema", "Actor", "OperationContext", "HistoryEvent",
           "HistoryFilter", "AppendResult", "HistoryPage", "HistoryRepository", "SQLiteHistoryRepository",
           "HistoryWriter", "HistoryQueryService"]
