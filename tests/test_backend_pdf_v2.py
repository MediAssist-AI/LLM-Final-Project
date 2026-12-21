import unittest

import pymupdf

from app.backend import build_backend
from app.demo import sample_pdf


class PDFSummaryBackendIntegrationTests(unittest.TestCase):
    def test_backend_routes_pdf_summary_to_v2_service(self):
        backend = build_backend(mock_rag=True)
        result, metrics = backend.summarize_document_v2_with_metrics(
            sample_pdf(),
            "reading-card.pdf",
            response_language="zh-CN",
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["document_title"], "reading-card.pdf")
        self.assertEqual(metrics["strategy"], "direct")
        self.assertEqual(metrics["model_calls"], 1)
        self.assertEqual(len(result["key_points"]), 2)
        self.assertIn("Offline demonstration", result["summary"])

    def test_partial_text_pdf_preserves_skipped_pages_for_localized_display(self):
        with pymupdf.open(stream=sample_pdf(), filetype="pdf") as document:
            document.new_page()
            data = document.tobytes()
        result, metrics = build_backend(mock_rag=True).summarize_document_v2_with_metrics(
            data, "with-blank.pdf", response_language="zh-CN",
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(metrics["pages_without_text"], [3])
        self.assertEqual([item["pages"] for item in result["key_points"]], [[1], [2]])


if __name__ == "__main__":
    unittest.main()
