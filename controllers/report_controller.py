"""Casos de uso del reporte manual, independientes de Flet."""
from pathlib import Path

from services.report_pdf_service import create_report_pdf
from services.report_service import OverdueLoanReport, Report


class ReportController:
    def __init__(self, overdue_loans: OverdueLoanReport, logo: Path):
        self.overdue_loans = overdue_loans
        self.logo = logo

    def preview_overdue_loans(self, start: str, end: str, responsible: str, code: str) -> Report:
        return self.overdue_loans.collect(start, end, responsible, code)

    def export_pdf(self, preview: Report) -> bytes:
        """Renderiza el resultado de la vista previa sin consultar de nuevo."""
        return create_report_pdf(preview, self.logo)
