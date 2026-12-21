import unittest
from unittest.mock import Mock, patch

from app.backend import AppBackend, BackendError, build_backend
from app.demo import sample_pdf
from app.mock_rag import DEMO_QUESTION, MockRAGService
from shared.cancellation import CancellationToken
from app.tools import run_tool


class ApplicationDemoTests(unittest.TestCase):
    def test_demo_uses_pdf_text_and_physical_pages(self):
        backend = build_backend(mock_rag=True)
        result = backend.summarize_document(sample_pdf(), "reading-card.pdf")
        self.assertEqual(result["status"], "ok")
        self.assertEqual([point["pages"] for point in result["key_points"]], [[1], [2]])
        self.assertIn("阅读卡", result["key_points"][1]["text"])
        self.assertEqual(backend.summarize_document(b"broken", "invalid.pdf")["error"]["code"],
                         "PDF_INVALID")

    def test_slow_demo_waits_only_for_simulated_answer(self):
        token = CancellationToken()
        with patch.object(token, "wait", return_value=False) as wait:
            normal = MockRAGService().answer_question(DEMO_QUESTION, cancellation_token=token)
            wait.assert_not_called()
            slow = MockRAGService(delay_seconds=15).answer_question(
                DEMO_QUESTION, cancellation_token=token,
            )
            wait.assert_called_once_with(15)
        self.assertEqual(slow["status"], "ok")
        self.assertEqual(slow["citations"], normal["citations"])
        self.assertEqual(slow["answer"], normal["answer"])

    def test_cancelled_simulation_does_not_publish_an_answer(self):
        token = CancellationToken()
        token.cancel()
        partial = Mock()
        result = MockRAGService(delay_seconds=15).answer_question(
            DEMO_QUESTION, cancellation_token=token, on_delta=partial,
        )
        self.assertEqual(result["error"]["code"], "GENERATION_CANCELLED")
        self.assertEqual(result["answer"], "")
        self.assertEqual(result["citations"], [])
        partial.assert_not_called()

    def test_tools_and_failure_paths(self):
        backend = build_backend(mock_rag=True)
        hits, error = run_tool(backend, "search_medical_knowledge", DEMO_QUESTION)
        self.assertIsNone(error)
        self.assertEqual(run_tool(backend, "get_source_evidence", hits[0]["source_id"])[0], hits)
        self.assertEqual(run_tool(backend, "get_source_evidence", "unknown"), ([], None))
        hits, error = run_tool(backend, "search_medical_knowledge", "", 0)
        self.assertEqual(hits, [])
        self.assertEqual(error["code"], "INVALID_INPUT")
        hits, error = run_tool(AppBackend(None, backend.documents), "search_medical_knowledge", DEMO_QUESTION)
        self.assertEqual(hits, [])
        self.assertEqual(error["code"], "INDEX_UNAVAILABLE")
        with self.assertRaises(BackendError):
            run_tool(backend, "unknown-tool", DEMO_QUESTION)

    def test_raised_timeout_is_safe_to_display(self):
        rag, documents = Mock(), Mock()
        rag.answer_question.side_effect = TimeoutError("private")
        documents.summarize_document.side_effect = TimeoutError("private")
        backend = AppBackend(rag, documents)
        for result in (backend.answer_question("问题"), backend.summarize_document(b"content")):
            self.assertEqual(result["error"]["code"], "MODEL_TIMEOUT")
            self.assertNotIn("private", str(result))
