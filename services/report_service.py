"""Resultados de reportes independientes de su origen y presentación."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from repositories.report_repository import OverdueLoanFilters, ReportRepository

COLOMBIA = timezone(timedelta(hours=-5))


@dataclass(frozen=True)
class ReportColumn:
    label: str
    width: int
    alignment: str = "LEFT"


@dataclass(frozen=True)
class Report:
    title: str
    subtitle: str
    source: str
    generated: datetime
    filters: tuple[str, ...]
    metrics: tuple[tuple[str, str], ...]
    columns: tuple[ReportColumn, ...]
    rows: tuple[tuple[str, ...], ...]
    criterion: str
    detail_title: str = "Detalle"
    empty_message: str = "No hay resultados para los filtros aplicados."


class OverdueLoanReport:
    # fix: delegar el acceso a SQLite al repositorio de reportes.
    def __init__(self, repository: ReportRepository):
        self.repository = repository

    @staticmethod
    def _date(value):
        if not value:
            return None
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() != value:
                raise ValueError
            return parsed
        except ValueError:
            raise ValueError("Escribe las fechas en formato AAAA-MM-DD.") from None

    def collect(self, start="", end="", responsible="", code="", *, now=None):
        start, end = self._date(start), self._date(end)
        if start and end and start > end:
            raise ValueError("La fecha inicial debe ser anterior o igual a la final.")
        responsible, code = responsible.strip(), code.strip().upper()
        if len(responsible) > 200 or len(code) > 64:
            raise ValueError("Revisa la longitud del responsable o del código.")
        generated = (now or datetime.now(COLOMBIA)).astimezone(COLOMBIA)
        cutoff = generated.date()
        filters = OverdueLoanFilters(cutoff, start, end, responsible, code)
        records = self.repository.list_overdue_loans(filters)
        rows = []
        units = 0
        for record in records:
            delay = (cutoff - record.due_on).days
            units += record.quantity
            rows.append((
                record.loan_code, record.asset_code, record.description, record.responsible,
                str(record.quantity), record.due_on.strftime("%d/%m/%Y"),
                f"{delay} día" if delay == 1 else f"{delay} días",
            ))
        return Report(
            "Informe de préstamos vencidos", "Equipos pendientes de devolución",
            "Módulo de Préstamos", generated,
            (f"Vencimiento: {start or 'sin inicio'} a {end or 'sin límite'}",
             f"Responsable: {responsible or 'todos'}", f"Código: {code or 'todos'}"),
            (("Préstamos vencidos", str(len(rows))), ("Unidades pendientes", str(units)),
             ("Fecha de corte", cutoff.strftime("%d/%m/%Y"))),
            tuple(ReportColumn(label, width, alignment) for label, width, alignment in (
                ("Préstamo", 105, "LEFT"), ("Código activo", 105, "LEFT"), ("Equipo", 205, "LEFT"),
                ("Responsable", 155, "LEFT"), ("Unid.", 42, "RIGHT"),
                ("Vencimiento", 92, "RIGHT"), ("Atraso", 66, "RIGHT"))),
            tuple(rows), "Fecha prevista anterior al corte y devolución pendiente.",
            "Detalle de préstamos", "No hay préstamos vencidos pendientes para los filtros aplicados.",
        )
