import unittest

from evaluation.retrieval_metrics import evaluate_case, summarize_results


class RetrievalEvaluationMetricTests(unittest.TestCase):
    def test_recall_and_mrr_use_ranked_relevant_ids(self):
        case = {
            "id": "multi-source",
            "query": "example",
            "expected_answerable": True,
            "relevant_source_ids": ["source-a", "source-b"],
        }
        result = {
            "status": "ok",
            "evidence": [
                {"source_id": "unrelated", "score": 0.9},
                {"source_id": "source-b", "score": 0.8},
                {"source_id": "source-a", "score": 0.7},
            ],
            "latency_ms": 12.0,
        }
        row = evaluate_case(case, result, top_k=2)
        self.assertEqual(row["recall_at_k"], 0.5)
        self.assertTrue(row["hit_at_k"])
        self.assertEqual(row["reciprocal_rank_at_k"], 0.5)
        self.assertTrue(row["answerable_accepted"])

    def test_rejected_answerable_query_gets_zero_retrieval_metrics(self):
        case = {
            "id": "missed",
            "query": "example",
            "expected_answerable": True,
            "relevant_source_ids": ["source-a"],
        }
        row = evaluate_case(
            case,
            {"status": "insufficient_evidence", "evidence": [], "latency_ms": 4.0},
            top_k=5,
        )
        self.assertEqual(row["recall_at_k"], 0.0)
        self.assertFalse(row["hit_at_k"])
        self.assertEqual(row["reciprocal_rank_at_k"], 0.0)
        self.assertFalse(row["answerable_accepted"])

    def test_unanswerable_case_tracks_abstention_and_false_accept(self):
        case = {
            "id": "unanswerable",
            "query": "unrelated",
            "expected_answerable": False,
            "relevant_source_ids": [],
        }
        abstained = evaluate_case(
            case, {"status": "insufficient_evidence", "evidence": []}, top_k=5
        )
        accepted = evaluate_case(
            case, {"status": "ok", "evidence": [{"source_id": "source-a"}]}, top_k=5
        )
        self.assertTrue(abstained["correct_abstention"])
        self.assertFalse(abstained["false_accept"])
        self.assertFalse(accepted["correct_abstention"])
        self.assertTrue(accepted["false_accept"])

    def test_summary_uses_macro_averages_and_reports_threshold_metrics(self):
        answerable_hit = {
            "expected_answerable": True, "recall_at_k": 1.0, "hit_at_k": True,
            "reciprocal_rank_at_k": 1.0, "answerable_accepted": True,
            "status": "ok", "latency_ms": 10.0,
        }
        answerable_miss = {
            "expected_answerable": True, "recall_at_k": 0.0, "hit_at_k": False,
            "reciprocal_rank_at_k": 0.0, "answerable_accepted": False,
            "status": "insufficient_evidence", "latency_ms": 30.0,
        }
        unanswerable_abstain = {
            "expected_answerable": False, "correct_abstention": True,
            "false_accept": False, "status": "insufficient_evidence",
            "latency_ms": 20.0,
        }
        summary = summarize_results(
            [answerable_hit, answerable_miss, unanswerable_abstain],
            top_k=5,
            threshold_enabled=True,
        )
        self.assertEqual(summary["recall_at_5"], 0.5)
        self.assertEqual(summary["hit_rate_at_5"], 0.5)
        self.assertEqual(summary["mrr_at_5"], 0.5)
        self.assertEqual(summary["answerable_acceptance_rate"], 0.5)
        self.assertEqual(summary["unanswerable_correct_abstention_rate"], 1.0)
        self.assertEqual(summary["latency_ms"]["mean"], 20.0)
        self.assertEqual(summary["latency_ms"]["median"], 20.0)

    def test_diagnostic_mode_does_not_claim_abstention_metrics(self):
        case = {
            "id": "unanswerable",
            "query": "unrelated",
            "expected_answerable": False,
            "relevant_source_ids": [],
        }
        row = evaluate_case(case, {"status": "ok", "evidence": []}, top_k=5)
        summary = summarize_results([row], top_k=5, threshold_enabled=False)
        self.assertIsNone(summary["unanswerable_correct_abstention_rate"])
        self.assertIsNone(summary["unanswerable_false_accept_rate"])

    def test_invalid_case_labels_are_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_case(
                {"id": "bad", "query": "x", "expected_answerable": True,
                 "relevant_source_ids": []},
                {"status": "ok", "evidence": []},
                top_k=5,
            )

    def test_top_k_must_be_positive_integer(self):
        with self.assertRaises(ValueError):
            evaluate_case(
                {"id": "ok", "query": "x", "expected_answerable": False,
                 "relevant_source_ids": []},
                {"status": "insufficient_evidence", "evidence": []},
                top_k=0,
            )


if __name__ == "__main__":
    unittest.main()
