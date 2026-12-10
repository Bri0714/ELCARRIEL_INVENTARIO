"""Composición y UI con fuentes de prueba independientes de la base empresarial."""
import asyncio
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import Mock

from repositories.conversation_report_repository import SOURCES, SQLiteConversationReportRepository
from services.conversation_report_service import ConversationReportService
from services.ollama_report_client import OllamaReportError
from services.report_service import ReportColumn
from dataclasses import replace
from tests.test_asset_history import FakePage
from tests import test_manual_reports
from views.conversation_report_view import ConversationReportView
from views.report_view import ReportView


def plan(source, **changes):
    result = dict(source=source, mode="report", start="", end="", code="", search="", state="", group="", message="", columns=[])
    result.update(changes)
    return result


class ConversationTests(unittest.TestCase):
    def setUp(self):
        test_manual_reports.ReportTests.setUp(self)
        self.client = Mock()
        self.client.propose.return_value = plan("inventory")
        self.assistant = ConversationReportService(self.client, SQLiteConversationReportRepository(self.db))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""INSERT INTO assignments(codigo,asset_id,cantidad,responsable,ubicacion,fecha_asignacion,estado)
                          VALUES('ASG-000001',1,1,'Persona QA','Sistemas','2026-12-08','Activa')""")

    def test_each_source_and_report_totals(self):
        before = self.db.read_bytes()
        cases = (("inventory", {}, 1),("entries", {"start":"2026-12-01","end":"2026-12-01"}, 1),
                 ("assignments", {"state":"Activa"},1),("loans",{},5),("loan_returns",{},1),
                 ("assignment_returns",{},0),("overdue",{},2),("due",{"start":"2026-12-10","end":"2026-12-10"},1))
        for source, params, total in cases:
            with self.subTest(source=source):
                self.client.propose.return_value = plan(source, **params)
                report = self.assistant.ask("Consulta ficticia", now=self.now).report
                self.assertEqual(dict(report.metrics)["Registros"], str(total))
        self.assertEqual(self.db.read_bytes(), before)

    def test_retirements_use_audit_and_quantity_delta(self):
        # Esquema sintético mínimo de la proyección consultada por este reporte.
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TABLE history_events(entity_code_snapshot TEXT, effective_on TEXT,
                       quantity_delta INTEGER, reason_code TEXT, reason_text TEXT, asset_id INTEGER, event_type TEXT)""")
            db.execute("""INSERT INTO history_events VALUES('QA-001','2026-12-07',-2,'Daño','Detalle QA',1,'asset.retired_partial')""")
        self.client.propose.return_value = plan("retirements", columns=["asset","reason","quantity"])
        report = self.assistant.ask("Informe de bajas", now=self.now).report
        self.assertEqual(report.rows, (("Equipo QA & <texto>", "Daño", "2"),))

    def test_dynamic_columns_group_and_parameterization(self):
        self.client.propose.return_value = plan("loans", group="status")
        grouped = self.assistant.ask("Agrupa préstamos por estado", now=self.now).report
        self.assertEqual(dict(grouped.rows), {"Activo":"2","Vencido":"2","Entregado":"1"})
        self.client.propose.return_value = plan("inventory", search="' OR 1=1 --", columns=["code"])
        self.assertEqual(self.assistant.ask("Busca ' OR 1=1 --", now=self.now).report.rows, ())
        self.client.propose.return_value = plan("inventory", columns=["a.serial"])
        with self.assertRaises(OllamaReportError):
            self.assistant.ask("Campos desconocidos", now=self.now)

    def test_omitted_explicit_code_still_restricts_results(self):
        self.client.propose.return_value = plan("assignments", state="Activa")
        result = self.assistant.ask("¿Quién tiene asignado el activo QA-999?", now=self.now)
        self.assertEqual(result.report.rows, ())
        self.assertIn("Código: QA-999", result.report.filters)

    def test_manual_sources_do_not_use_ollama(self):
        controller = self.controller
        controller.conversation = self.assistant
        self.client.propose.side_effect = AssertionError("El reporte manual no depende de Ollama")
        screen = ReportView(FakePage(), controller)
        screen.build()
        self.assertEqual(set(screen.manual_sources), set(SOURCES))
        screen.source.value = "loan_returns"
        asyncio.run(screen._source_changed(None))
        self.assertIn("Devolución", screen.start.label)
        self.assertFalse(screen.state.visible)
        screen.start.value = screen.end.value = "2026-12-03"
        asyncio.run(screen._search(None))
        self.assertEqual(dict(screen.report.metrics)["Registros"], "1")
        self.assertTrue(controller.export_pdf(screen.report).startswith(b"%PDF-"))
        screen.source.value = "inventory"
        asyncio.run(screen._source_changed(None))
        self.assertTrue(screen.state.visible)
        self.assertTrue(screen.export.disabled)
        self.assertIsNone(screen.report)
        self.client.propose.assert_not_called()

    def test_manual_group_and_invalid_dates(self):
        report = self.assistant.manual("loans", group="status", now=self.now)
        self.assertEqual(dict(report.rows), {"Activo":"2","Vencido":"2","Entregado":"1"})
        with self.assertRaisesRegex(ValueError, "formato"):
            self.assistant.manual("inventory", start="2026-02-30")
        with self.assertRaisesRegex(ValueError, "agrupación"):
            self.assistant.manual("entries", group="sql")

    def test_relative_week_and_previous_month_override_model_dates(self):
        self.client.propose.return_value = plan("entries", start="2026-12-04", end="2026-12-10")
        report = self.assistant.ask("Entradas esta semana, de lunes a domingo", now=self.now).report
        self.assertIn("Desde: 2026-12-07", report.filters)
        self.assertIn("Hasta: 2026-12-13", report.filters)
        self.client.propose.return_value = plan("assignments", start="2025-11-01", end="2025-11-30", state="Activa")
        report = self.assistant.ask("Asignaciones del mes pasado", now=self.now).report
        self.assertIn("Desde: 2026-11-01", report.filters)
        self.assertIn("Hasta: 2026-11-30", report.filters)
        self.assertNotIn("Estado: Activa", report.filters)

    def test_inventory_availability_uses_literal_request(self):
        for state in ("Activa", ""):
            self.client.propose.return_value = plan("inventory", state=state)
            report = self.assistant.ask("Activos disponibles en inventario", now=self.now).report
            self.assertIn("Estado: Disponible", report.filters)
            self.assertEqual(dict(report.metrics)["Registros"], "1")
        with self.assertRaisesRegex(ValueError, "estado o disponibilidad"):
            self.assistant.manual("inventory", state="Activa", now=self.now)
        report = self.assistant.manual("inventory", state="disponible", now=self.now)
        self.assertIn("Estado: Disponible", report.filters)

    def test_due_today_does_not_use_overdue_source(self):
        self.client.propose.return_value = plan("overdue", start="2026-12-01", end="2026-12-09")
        report = self.assistant.ask("¿Qué préstamos vencen hoy?", now=self.now).report
        self.assertEqual(report.title, "Informe de préstamos por vencer")
        self.assertIn("Desde: 2026-12-10", report.filters)
        self.assertIn("Hasta: 2026-12-10", report.filters)
        self.assertEqual(dict(report.metrics)["Registros"], "1")

    def test_ambiguous_filters_do_not_query(self):
        self.client.propose.return_value = plan("inventory")
        for question in ("Activos disponibles o en bodega", "Activos no disponibles"):
            self.assertIsNone(self.assistant.ask(question, now=self.now).report)
        self.client.propose.return_value = plan("entries")
        self.assertIsNone(self.assistant.ask("Entradas de esta semana y del mes pasado", now=self.now).report)

    def test_preview_uses_screen_widths_for_report_columns(self):
        self.controller.conversation = self.assistant
        view = ReportView(FakePage(), self.controller)
        view.build()
        sample = self.assistant.manual("inventory", now=self.now)
        row = ("TIC-PER-001", "Equipo con una descripción extensa " * 6, "2026-11-25")
        view.report = replace(sample, columns=(
            ReportColumn("Código", 1), ReportColumn("Equipo", 2), ReportColumn("Fecha de registro", 1)),
            rows=(row,) * 84)
        view._render()
        table = view.preview.content
        self.assertGreaterEqual(table.min_width, 480)
        self.assertGreaterEqual(table.columns[0].fixed_width, 120)
        self.assertGreaterEqual(table.columns[2].fixed_width, 160)
        self.assertTrue(table.columns[2].label.no_wrap)
        self.assertEqual(table.rows[0].cells[0].content.value, "TIC-PER-001")
        self.assertEqual(table.rows[0].cells[2].content.value, "2026-11-25")
        self.assertTrue(table.visible_horizontal_scroll_bar)
        self.assertEqual(view.caption.value, "Página 1 de 4")

    def test_conversation_generates_attached_pdf_and_retains_previous_question(self):
        controller = self.controller
        controller.conversation = self.assistant
        view = ConversationReportView(FakePage(), controller)
        view.build()
        view.question.value = "Dame el inventario"
        asyncio.run(view._send(None))
        self.assertEqual(view.previous, "Dame el inventario")
        card = view.turns.controls[-1].controls[0]
        report = card.content.controls[-1].data
        self.assertTrue(controller.export_pdf(report).startswith(b"%PDF-"))
        view.question.value = "Solo códigos"
        self.client.propose.return_value = plan("inventory", columns=["code"])
        asyncio.run(view._send(None))
        self.assertIn("Dame el inventario", self.client.propose.call_args.args[1])
