import io
import json
import unittest
from threading import Lock
from unittest.mock import patch

import pymupdf

from app.demo import DemoDocumentModel
from document.service_v2 import DocumentSummaryServiceV2, SYNTHESIS_MAX_TOKENS
from shared.contracts import ModelClient


def make_pdf(*page_texts):
    with pymupdf.open() as document:
        for text in page_texts:
            page = document.new_page()
            if text:
                page.insert_textbox(
                    pymupdf.Rect(40, 40, 550, 760),
                    text,
                    fontsize=7,
                )
        return document.tobytes()


class FakeModelClient(ModelClient):
    def __init__(self):
        self.calls = []
        self.lock = Lock()

    def generate(self, messages, config=None):
        mode = messages[0]["content"]
        payload = json.loads(messages[-1]["content"])
        with self.lock:
            self.calls.append((mode, payload, config))

        if "MAP MODE" in mode:
            pages = sorted({item["page"] for item in payload["pages"]})
            content = {
                "chunk_summary": "A concise chunk summary.",
                "facts": [
                    {
                        "text": f"Fact supported by physical page {page}.",
                        "pages": [page],
                        "kind": "other",
                    }
                    for page in pages[:3]
                ],
            }
        else:
            pages = sorted(
                {page["page"] for page in payload.get("pages", [])}
                | {
                    page
                    for chunk in payload.get("extracted_chunk_notes", [])
                    for fact in chunk.get("facts", [])
                    for page in fact.get("pages", [])
                }
            )
            if not pages:
                pages = [1]
            content = {
                "summary": "### Overview\nA concise whole-document summary.",
                "key_points": [
                    {
                        "text": f"Key point supported by physical page {page}.",
                        "pages": [page],
                    }
                    for page in pages[:12]
                ],
            }

        return {
            "status": "ok",
            "text": json.dumps(content),
            "model": "fake-qwen",
            "latency_ms": 2.0,
            "error": None,
        }


class DocumentSummaryV2Tests(unittest.TestCase):
    def setUp(self):
        self.model = FakeModelClient()
        self.service = DocumentSummaryServiceV2(self.model)

    def test_small_pdf_uses_one_direct_model_call(self):
        result, metrics = self.service.summarize_document_with_metrics(
            make_pdf("Research question and methods.", "Results and conclusion."),
            "paper.pdf",
            response_language="en",
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["document_title"], "paper.pdf")
        self.assertTrue(result["summary"].startswith("### Overview"))
        self.assertEqual(metrics["strategy"], "direct")
        self.assertEqual(metrics["model_calls"], 1)
        self.assertEqual(len(self.model.calls), 1)
        self.assertEqual(result["key_points"][0]["pages"], [1])

    def test_large_pdf_uses_parallel_map_then_one_synthesis_call(self):
        long_text = "Research methods and experimental findings. " * 35
        service = DocumentSummaryServiceV2(self.model, max_workers=2)
        with patch("document.service_v2.DIRECT_MAX_CHARS", 100), patch(
            "document.service_v2.MAP_CHUNK_CHARS", 300
        ):
            result, metrics = service.summarize_document_with_metrics(
                make_pdf(long_text, long_text), "long-paper.pdf"
            )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(metrics["strategy"], "parallel_map_reduce")
        self.assertGreaterEqual(metrics["chunk_count"], 2)
        self.assertEqual(metrics["model_calls"], metrics["chunk_count"] + 1)
        self.assertEqual(metrics["model_calls_planned"], metrics["chunk_count"] + 1)
        self.assertEqual(len(self.model.calls), metrics["model_calls"])
        self.assertEqual(len(metrics["model_call_details"]), metrics["model_calls"])
        stages = [call["stage"] for call in metrics["model_call_details"]]
        self.assertEqual(stages.count("synthesis"), 1)
        self.assertEqual(sum(stage.startswith("map_") for stage in stages), metrics["chunk_count"])
        self.assertGreater(metrics["model_wall_ms_sum"], 0)
        self.assertTrue(any("MAP MODE" in call[0] for call in self.model.calls))
        self.assertTrue(any("SYNTHESIS MODE" in call[0] for call in self.model.calls))
        synthesis_call = next(call for call in self.model.calls if "SYNTHESIS MODE" in call[0])
        self.assertEqual(synthesis_call[2]["max_tokens"], SYNTHESIS_MAX_TOKENS)
        self.assertEqual(SYNTHESIS_MAX_TOKENS, 2_000)

    def test_default_map_concurrency_is_three(self):
        self.assertEqual(DocumentSummaryServiceV2(self.model).max_workers, 3)

    def test_failed_provider_call_is_counted_and_diagnosed(self):
        class TimeoutModel(FakeModelClient):
            def generate(self, messages, config=None):
                with self.lock:
                    self.calls.append((messages[0]["content"], json.loads(messages[-1]["content"]), config))
                return {
                    "status": "error",
                    "text": "",
                    "model": "fake-qwen",
                    "latency_ms": 123.0,
                    "error": {
                        "code": "MODEL_TIMEOUT",
                        "message": "Timed out.",
                        "retryable": True,
                    },
                }

        model = TimeoutModel()
        service = DocumentSummaryServiceV2(model)
        result, metrics = service.summarize_document_with_metrics(
            make_pdf("A short source page."), "timeout.pdf"
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "MODEL_TIMEOUT")
        self.assertEqual(metrics["model_calls"], 1)
        self.assertEqual(metrics["model_calls_planned"], 1)
        self.assertEqual(len(metrics["model_call_details"]), 1)
        self.assertEqual(metrics["model_call_details"][0]["stage"], "direct")
        self.assertEqual(metrics["model_call_details"][0]["status"], "error")
        self.assertEqual(metrics["model_call_details"][0]["error_code"], "MODEL_TIMEOUT")

    def test_invalid_page_citation_is_rejected(self):
        class InvalidCitationModel(FakeModelClient):
            def generate(self, messages, config=None):
                return {
                    "status": "ok",
                    "text": json.dumps({
                        "summary": "A summary.",
                        "key_points": [{"text": "Unsupported page.", "pages": [99]}],
                    }),
                    "model": "fake",
                    "latency_ms": 1.0,
                    "error": None,
                }

        service = DocumentSummaryServiceV2(InvalidCitationModel())
        result = service.summarize_document(make_pdf("One page."), "one.pdf")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "MODEL_OUTPUT_INVALID")
        self.assertEqual(result["summary"], "")
        self.assertEqual(result["key_points"], [])

    def test_duplicate_key_points_are_removed(self):
        class DuplicateModel(FakeModelClient):
            def generate(self, messages, config=None):
                return {
                    "status": "ok",
                    "text": json.dumps({
                        "summary": "A summary.",
                        "key_points": [
                            {"text": "The main result is positive.", "pages": [1]},
                            {"text": "The main result is positive!", "pages": [1]},
                            {"text": "A separate method was used.", "pages": [1]},
                        ],
                    }),
                    "model": "fake",
                    "latency_ms": 1.0,
                    "error": None,
                }

        result = DocumentSummaryServiceV2(DuplicateModel()).summarize_document(
            make_pdf("A page."), "one.pdf"
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["key_points"]), 2)

    def test_malformed_pdf_fails_without_model_call(self):
        result = self.service.summarize_document(b"%PDF-1.7 broken", "broken.pdf")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "PDF_INVALID")
        self.assertEqual(self.model.calls, [])

    def test_file_stream_position_is_preserved(self):
        stream = io.BytesIO(make_pdf("Streamed page."))
        stream.seek(3)
        result = self.service.summarize_document(stream, "stream.pdf")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(stream.tell(), 3)

    def test_offline_demo_model_supports_direct_and_map_reduce_modes(self):
        demo_service = DocumentSummaryServiceV2(DemoDocumentModel())
        direct = demo_service.summarize_document(
            make_pdf("Offline demo page one.", "Offline demo page two."),
            "demo.pdf",
            response_language="zh-CN",
        )
        self.assertEqual(direct["status"], "ok")
        self.assertIn("Offline demonstration", direct["summary"])
        self.assertEqual(len(direct["key_points"]), 2)

        long_text = "Offline demo page content. " * 40
        with patch("document.service_v2.DIRECT_MAX_CHARS", 100), patch(
            "document.service_v2.MAP_CHUNK_CHARS", 300
        ):
            mapped = demo_service.summarize_document(
                make_pdf(long_text, long_text), "demo-long.pdf"
            )
        self.assertEqual(mapped["status"], "ok")
        self.assertIn("Offline demonstration", mapped["summary"])

    def test_empty_text_pdf_fails_without_model_call(self):
        result = self.service.summarize_document(make_pdf(""), "blank.pdf")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "PDF_NO_TEXT")
        self.assertEqual(self.model.calls, [])


if __name__ == "__main__":
    unittest.main()
