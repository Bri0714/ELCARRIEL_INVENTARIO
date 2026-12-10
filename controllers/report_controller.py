"""Casos de uso del reporte manual, independientes de Flet."""
from pathlib import Path

from services.report_pdf_service import create_report_pdf
from services.report_assistant_service import ReportAssistantService, ReportProposal
from services.conversation_report_service import ConversationReportService
from services.report_service import OverdueLoanReport, Report


class ReportController:
    def __init__(self, overdue_loans: OverdueLoanReport, logo: Path, assistant: ReportAssistantService | None = None,
                 conversation: ConversationReportService | None = None):
        self.overdue_loans = overdue_loans
        self.logo = logo
        self.assistant = assistant
        self.conversation = conversation

    def ask(self, question: str, previous: str = ""):
        if self.conversation is None:
            raise ValueError("El asistente local no está habilitado.")
        return self.conversation.ask(question, previous)

    def manual_options(self):
        return self.conversation.manual_options() if self.conversation else {}

    def preview_manual(self, source, start, end, search, code, state, group):
        if self.conversation is None:
            raise ValueError("El reporte manual general no está habilitado.")
        return self.conversation.manual(source, start, end, search, code, state, group)

    def propose_filters(self, question: str) -> ReportProposal:
        if self.assistant is None:
            raise ValueError("El asistente local no está habilitado.")
        return self.assistant.interpret(question)

    def preview_overdue_loans(self, start: str, end: str, responsible: str, code: str) -> Report:
        return self.overdue_loans.collect(start, end, responsible, code)

    def export_pdf(self, preview: Report) -> bytes:
        """Renderiza el resultado de la vista previa sin consultar de nuevo."""
        return create_report_pdf(preview, self.logo)
