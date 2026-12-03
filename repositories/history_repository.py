# fix: separar contrato e implementación siguiendo los repositorios existentes.
"""Contrato de persistencia del módulo Historial."""

from abc import ABC, abstractmethod
from history_models import AppendResult, HistoryFilter, HistoryPage


class HistoryRepository(ABC):
    @abstractmethod
    def append(self, db, operation, events, payload_digest) -> AppendResult:
        raise NotImplementedError

    @abstractmethod
    def find_operation(self, db, operation) -> AppendResult | None:
        raise NotImplementedError

    @abstractmethod
    def list_events(self, db, filters: HistoryFilter) -> HistoryPage:
        raise NotImplementedError

    @abstractmethod
    def get_event(self, db, event_id: int) -> dict | None:
        raise NotImplementedError


