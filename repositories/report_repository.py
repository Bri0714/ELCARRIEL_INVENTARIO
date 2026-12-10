"""Contrato de lectura para los informes de préstamos."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class OverdueLoanFilters:
    cutoff: date
    start: date | None
    end: date | None
    responsible: str
    code: str


@dataclass(frozen=True)
class OverdueLoanRow:
    loan_code: str
    asset_code: str
    description: str
    responsible: str
    quantity: int
    due_on: date


class ReportRepository(ABC):
    @abstractmethod
    def list_overdue_loans(self, filters: OverdueLoanFilters) -> tuple[OverdueLoanRow, ...]:
        """Devuelve préstamos pendientes ordenados por vencimiento y código."""
        raise NotImplementedError
