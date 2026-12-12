import unittest
from unittest.mock import Mock

from app.backend import AppBackend, BackendError, cited_evidence
from app.mock_rag import DEMO_QUESTION, MockRAGService
from shared.cancellation import CancellationToken


class AppContractsTests(unittest.TestCase):
    def setUp(self):
        self.rag = MockRAGService()
        self.backend = AppBackend(self.rag, Mock())

    def test_show_only_cited_evidence(self):
        result = self.backend.answer_question(DEMO_QUESTION)
        source = result["evidence"][0]
        result["evidence"].append(dict(source, source_id="uncited"))
        self.assertEqual(cited_evidence(result), [source])
        self.assertEqual(self.backend.get_source_evidence(source["source_id"]), source)
        self.assertIsNone(self.backend.get_source_evidence("missing"))

    def test_unknown_citation_is_not_displayed(self):
        result = self.rag.answer_question(DEMO_QUESTION)
        result["citations"] = ["not-in-evidence"]
        self.backend.rag = Mock()
        self.backend.rag.answer_question.return_value = result
        answer = self.backend.answer_question(DEMO_QUESTION)
        self.assertEqual(answer["error"]["code"], "MODEL_OUTPUT_INVALID")
        self.assertEqual(answer["answer"], "")

    def test_business_status_and_index_failure_are_distinct(self):
        self.assertEqual(self.backend.answer_question("其他问题")["status"], "insufficient_evidence")
        self.backend.rag = None
        self.assertEqual(self.backend.answer_question("其他问题")["error"]["code"], "INDEX_UNAVAILABLE")
        with self.assertRaises(BackendError) as failure:
            self.backend.get_source_evidence("demo-p001-c001")
        self.assertEqual(failure.exception.code, "INDEX_UNAVAILABLE")

    def test_answer_question_forwards_cancellation_and_stream_updates(self):
        token = CancellationToken()
        updates = []
        result = self.backend.answer_question(
            DEMO_QUESTION,
            cancellation_token=token,
            on_delta=updates.append,
        )
        self.assertEqual(result["status"], "ok")
        self.assertTrue(updates)
        self.assertTrue(updates[0].startswith("【虚构联调数据】"))

    def test_pre_cancelled_answer_returns_generation_cancelled(self):
        token = CancellationToken()
        token.cancel()
        result = self.backend.answer_question(
            DEMO_QUESTION,
            cancellation_token=token,
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "GENERATION_CANCELLED")

    def test_invalid_requests_do_not_reach_rag(self):
        self.backend.rag = Mock()
        self.assertEqual(self.backend.answer_question("  ")["error"]["code"], "INVALID_INPUT")
        for top_k in (False, 0, 21):
            self.assertEqual(self.backend.search_medical_knowledge("示例", top_k)["error"]["code"],
                             "INVALID_INPUT")
        self.assertEqual(self.backend.rag.mock_calls, [])
