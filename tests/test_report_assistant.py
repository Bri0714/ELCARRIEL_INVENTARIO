import asyncio
from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from controllers.report_controller import ReportController
from services.ollama_report_client import OllamaReportClient, OllamaReportError
from services.report_assistant_service import ReportAssistantService
from tests.test_asset_history import FakePage
from views.report_view import ReportView


def response(**changes):
    return dict(status="ready", start="", end="", responsible="", code="", message="") | changes


class ReportAssistantTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.service = ReportAssistantService(self.client)

    def test_local_transport_never_uses_a_remote_host(self):
        with patch("services.ollama_report_client.HTTPConnection") as connect:
            reply = connect.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = b'{"model":"qwen3:4b","done":true,"message":{"content":"{}"}}'
            self.assertEqual(OllamaReportClient().propose("Reglas", "Caso ficticio", {}), {})
            connect.assert_called_once_with("127.0.0.1", 11434, timeout=90)
            self.assertEqual(connect.return_value.request.call_args.args[:2], ("POST", "/api/chat"))

    def test_bad_proposals_are_rejected(self):
        for payload in (response(start="2026-02-30"), response(start="2026-12-10", end="2026-12-01"),
                        response(status="out_of_scope", code="PRE-01"), response(sql="SELECT * FROM loans")):
            with self.subTest(payload=payload), self.assertRaises(OllamaReportError):
                self.client.propose.return_value = payload
                self.service.interpret("Caso QA")

    def test_scope_and_clarification_return_distinct_messages(self):
        for status in ("clarify", "out_of_scope", "unsupported"):
            self.client.propose.return_value = response(status=status, message="¿De qué año?")
            result = self.service.interpret("Caso QA", today=date(2026, 12, 10))
            self.assertEqual(result.status, status)
            self.assertFalse(result.start)
            self.assertTrue(result.message)

    def test_proposal_fills_filters_without_querying(self):
        manual = Mock()
        self.client.propose.return_value = response(start="2026-11-01", end="2026-11-30", code="QA-001")
        view = ReportView(FakePage(), ReportController(manual, None, self.service))
        view.build()
        view.question.value = "Préstamos vencidos de noviembre para QA-001"
        asyncio.run(view._propose(None))
        self.assertEqual(view._filter_values(), ("2026-11-01", "2026-11-30", "", "QA-001"))
        self.assertTrue(view.export.disabled)
        manual.collect.assert_not_called()

    def test_code_not_in_request_is_discarded_before_preview(self):
        self.client.propose.return_value = response(code="PRE-000999")
        proposal = self.service.interpret("Préstamos vencidos de noviembre")
        self.assertEqual(proposal.code, "")
        self.assertIn("descartó un código", proposal.message)

    def test_explicit_write_is_rejected_before_ollama(self):
        self.assertEqual(self.service.interpret("Registra la devolución de PRE-000002").status, "unsupported")
        self.client.propose.assert_not_called()

    def test_ollama_unavailable_keeps_manual_filters_and_export(self):
        self.client.propose.side_effect = OllamaReportError("Ollama no disponible")
        view = ReportView(FakePage(), ReportController(Mock(), None, self.service))
        view.question.value = "Caso QA"
        view.code.value = "QA-001"
        view.report = SimpleNamespace()
        asyncio.run(view._propose(None))
        self.assertEqual(view.code.value, "QA-001")
        self.assertIsNotNone(view.report)
        self.assertFalse(view.search.disabled)
