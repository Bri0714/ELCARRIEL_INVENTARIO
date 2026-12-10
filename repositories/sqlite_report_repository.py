"""Lectura parametrizada de reportes, sin cambios en la base SQLite."""
from datetime import date
from pathlib import Path

from repositories.history_connection import connection
from repositories.report_repository import OverdueLoanFilters, OverdueLoanRow, ReportRepository


class SQLiteReportRepository(ReportRepository):
    def __init__(self, database_path: Path | str):
        self.database_path = database_path

    def list_overdue_loans(self, filters: OverdueLoanFilters) -> tuple[OverdueLoanRow, ...]:
        conditions = ["l.estado IN ('Activo','Vencido')", "l.fecha_devolucion IS NULL", "l.fecha_vencimiento < ?"]
        values = [filters.cutoff.isoformat()]
        for condition, value in (
            ("l.fecha_vencimiento >= ?", filters.start.isoformat() if filters.start else None),
            ("l.fecha_vencimiento <= ?", filters.end.isoformat() if filters.end else None),
            ("instr(lower(l.responsable), lower(?)) > 0", filters.responsible),
        ):
            if value:
                conditions.append(condition)
                values.append(value)
        if filters.code:
            conditions.append("(l.codigo = ? OR a.codigo = ?)")
            values.extend((filters.code, filters.code))

        sql = (
            "SELECT l.codigo, a.codigo, a.descripcion, l.responsable, l.cantidad, l.fecha_vencimiento "
            "FROM loans l JOIN assets a ON a.id=l.asset_id WHERE "
            + " AND ".join(conditions)
            + " ORDER BY l.fecha_vencimiento, l.codigo"
        )
        with connection(self.database_path, readonly=True) as db:
            return tuple(
                OverdueLoanRow(loan, asset, description, person, quantity, date.fromisoformat(due))
                for loan, asset, description, person, quantity, due in db.execute(sql, values)
            )
