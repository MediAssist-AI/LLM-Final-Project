import unittest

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


if __name__ == "__main__":
    unittest.main()
