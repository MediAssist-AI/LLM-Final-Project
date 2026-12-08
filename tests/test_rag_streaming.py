import json
import unittest

from rag.service_v2_final import RAGService
from shared.cancellation import CancellationToken


SOURCE = {
    "source_id": "test-p001-c001",
    "document_id": "test",
    "document_title": "Synthetic test guide",
    "source_organization": None,
    "source_url": None,
    "page": 1,
    "section_title": None,
    "text": "Synthetic evidence for interface tests only.",
    "score": 0.9,
}


class FakeRetriever:
    def search_medical_knowledge(self, query, top_k=5):
        return {
            "status": "ok",
            "query": query,
            "evidence": [SOURCE],
            "latency_ms": 0.1,
            "error": None,
        }

    def get_source_evidence(self, source_id):
        return SOURCE if source_id == SOURCE["source_id"] else None


class StreamingModel:
    def __init__(self):
        self.stream_calls = 0
        self.generate_calls = 0

    def generate_stream(self, messages, config=None, *, cancellation_token=None, on_delta=None):
        self.stream_calls += 1
        raw = json.dumps({
            "answer": "The guide contains synthetic information [test-p001-c001].",
            "citations": ["test-p001-c001"],
            "insufficient_evidence": False,
        })
        if on_delta is not None:
            on_delta(raw)
        return {
            "status": "ok",
            "text": raw,
            "model": "test-model",
            "latency_ms": 1.0,
            "error": None,
        }

    def generate(self, messages, config=None):
        self.generate_calls += 1
        raise AssertionError("Streaming generation should be used for cancellable Q&A.")


class RagStreamingTests(unittest.TestCase):
    def test_cancellable_answer_uses_streaming_model_and_validates_full_json(self):
        model = StreamingModel()
        service = RAGService(model, "unused-test-index")
        service.retriever = FakeRetriever()
        token = CancellationToken()
        received = []

        result = service.answer_question(
            "What does the guide say?",
            response_language="en",
            cancellation_token=token,
            on_delta=received.append,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["citations"], ["test-p001-c001"])
        self.assertEqual(model.stream_calls, 1)
        self.assertEqual(model.generate_calls, 0)
        self.assertEqual(len(received), 1)

    def test_cancellation_after_retrieval_skips_model_generation(self):
        token = CancellationToken()

        class CancellingRetriever(FakeRetriever):
            def search_medical_knowledge(self, query, top_k=5):
                token.cancel()
                return super().search_medical_knowledge(query, top_k)

        model = StreamingModel()
        service = RAGService(model, "unused-test-index")
        service.retriever = CancellingRetriever()

        result = service.answer_question(
            "What does the guide say?",
            cancellation_token=token,
        )

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "GENERATION_CANCELLED")
        self.assertEqual(model.stream_calls, 0)
        self.assertEqual(model.generate_calls, 0)


if __name__ == "__main__":
    unittest.main()
