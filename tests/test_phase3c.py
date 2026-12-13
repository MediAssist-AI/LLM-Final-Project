"""Transport-isolated tests for the four-case Phase 3C CLI."""
from contextlib import redirect_stderr, redirect_stdout, ExitStack
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation import run_phase3c as runner


def reply(text, model="frozen-model-v1"):
    body = {"choices": [{"message": {"content": text}}]}
    if model is not None:
        body["model"] = model
    return BytesIO(json.dumps(body).encode())


def answer(sid="source1"):
    return json.dumps({"answer": f"Synthetic example [{sid}].",
                       "citations": [sid], "insufficient_evidence": False})


class ControlledRunTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.out = root / "output"
        self.logs = StringIO()
        stack.enter_context(redirect_stdout(self.logs))
        stack.enter_context(redirect_stderr(self.logs))
        stack.enter_context(patch.dict(os.environ, {
            "QWEN_BASE_URL": "https://example.invalid/v1", "QWEN_MODEL": "frozen-model-v1",
            "QWEN_API_KEY": "private-test-token",
        }, clear=True))
        stack.enter_context(patch.object(runner, "ROOT", root))
        stack.enter_context(patch.object(runner, "OUTPUT", self.out))
        self.transport = stack.enter_context(patch.object(runner.qwen, "urlopen"))
        self.retrieval = stack.enter_context(patch.object(
            runner.rag.MedicalRetriever, "search_medical_knowledge",
            side_effect=AssertionError("No live retrieval"),
        ))
        # These tests do not require ignored experiment files or any actual index.
        ids = [f"source{i}" for i in range(1, 7)]
        rows = [{"id": name, "query": f"Question {name}?", "dense_top5": ids[:5],
                 "hybrid_top5": [ids[i] for i in (0, 1, 5, 3, 2)]} for name in ("T04", "T09", "T12")]
        fixture = {
            runner.RANKINGS: json.dumps({"test": {"rows": rows}}),
            runner.METADATA: "\n".join(json.dumps({"source_id": sid, "text": sid}) for sid in ids),
        }
        for name, content in fixture.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(content, encoding="utf-8")
        stack.enter_context(patch.object(runner, "FROZEN", {
            k: sha256(v.encode()).hexdigest() for k, v in fixture.items()
        }))

    def report(self):
        self.retrieval.assert_not_called()
        return json.loads((self.out / "results.json").read_bytes())

    def test_offline_check_default_and_missing_configuration_never_call(self):
        self.assertEqual(runner.main([]), 0)
        self.assertEqual(runner.main(["--check"]), 0)
        os.environ["QWEN_MODEL"] = ""
        self.assertEqual(runner.main(["--run"]), 2)
        self.transport.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_modified_ranking_fails_closed_before_billing(self):
        (runner.ROOT / runner.RANKINGS).write_text("{}", encoding="utf-8")
        self.assertEqual(runner.main(["--run"]), 2)
        self.transport.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_no_abbreviated_run_flag(self):
        with self.assertRaises(SystemExit):
            runner.main(["--r"])
        self.transport.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_four_calls_same_settings_and_unchanged_order_no_repeat(self):
        self.transport.side_effect = [reply(answer()) for _ in range(4)]
        self.assertEqual(runner.main(["--run"]), 0)
        report = self.report()
        self.assertEqual(report["summary"]["initial_requests"], 4)
        self.assertEqual(report["summary"]["validation_retries"], 0)
        self.assertEqual(report["summary"]["model_consistency"], "same_reported_id")
        payloads = []
        for call, case in zip(self.transport.call_args_list, report["cases"]):
            body = json.loads(call.args[0].data)
            self.assertEqual(body["temperature"], 0.1)
            self.assertEqual(body["max_tokens"], 1024)
            self.assertEqual(call.kwargs["timeout"], 60.0)
            self.assertEqual(body["model"], "frozen-model-v1")
            msg = json.loads(body["messages"][1]["content"])
            self.assertEqual([e["source_id"] for e in msg["evidence"]], case["source_ids"])
            self.assertEqual(case["initial_validation"], "passed")
            self.assertEqual(case["inline_citations"], case["citations"])
            self.assertGreaterEqual(case["model_latency_ms"], 0)
            payloads.append(body)
        self.assertEqual(len(payloads), 4)
        first, second = payloads[:2]
        a, b = [json.loads(p["messages"][1].pop("content")) for p in (first, second)]
        self.assertEqual(first, second)
        self.assertNotEqual(a.pop("evidence"), b.pop("evidence"))
        self.assertEqual(a, b)
        self.assertEqual(report["cases"][1]["source_ids"],
                         ["source1", "source2", "source6", "source4", "source3"])
        self.assertEqual(runner.main(["--run"]), 2)
        self.assertEqual(self.report(), report)
        self.assertEqual(self.transport.call_count, 4)

    def test_one_retry_and_controlled_abstention_preserve_both_attempts(self):
        refusal = json.dumps({"answer": "Model declined.", "citations": [], "insufficient_evidence": True})
        self.transport.side_effect = [
            reply(answer("source6")), reply(refusal), reply(answer("source6")),
            reply(answer()), reply(answer()),
        ]
        self.assertEqual(runner.main(["--run"]), 0)
        report = self.report()
        case = report["cases"][0]
        self.assertEqual(self.transport.call_count, 5)
        self.assertEqual(report["summary"]["validation_retries"], 1)
        self.assertTrue(case["retried"])
        self.assertEqual(case["initial_validation"], "failed")
        self.assertEqual(case["attempts"][0]["citations"], ["source6"])
        self.assertEqual(case["attempts"][1]["answer"], "Model declined.")
        self.assertEqual(case["final_status"], "insufficient_evidence")
        self.assertNotEqual(case["answer"], "Model declined.")
        self.assertEqual(case["model_latency_ms"],
                         round(sum(a["model_latency_ms"] for a in case["attempts"]), 3))
        self.assertIn("Model declined.", (self.out / "review.md").read_text(encoding="utf-8"))

    def test_validation_failure_ceiling(self):
        self.transport.side_effect = [reply("not JSON") for _ in range(8)]
        self.assertEqual(runner.main(["--run"]), 1)
        report = self.report()
        self.assertEqual(self.transport.call_count, 8)
        self.assertEqual(report["summary"]["initial_requests"], 4)
        self.assertEqual(report["summary"]["validation_retries"], 4)
        self.assertEqual(report["summary"]["failed_validation_attempts"], 8)
        self.assertEqual(report["summary"]["total_requests"], 8)
        self.assertTrue(all(c["error_code"] == "MODEL_OUTPUT_INVALID" for c in report["cases"]))

    def test_timeout_and_invalid_envelope_do_not_trigger_service_retries(self):
        self.transport.side_effect = [TimeoutError("private-test-token"), BytesIO(b"{}"),
                                      reply(answer()), reply(answer())]
        self.assertEqual(runner.main(["--run"]), 1)
        report = self.report()
        self.assertEqual(self.transport.call_count, 4)
        self.assertEqual(report["summary"]["provider_or_client_errors"], 2)
        self.assertEqual(report["summary"]["validation_retries"], 0)
        self.assertEqual(report["cases"][0]["initial_validation"], "not_run")
        self.assertEqual(report["cases"][0]["error_code"], "MODEL_TIMEOUT")
        self.assertNotIn("private-test-token", json.dumps(report))

    def test_missing_reported_model_does_not_inherit_requested_id(self):
        self.transport.side_effect = [reply(answer(), None) for _ in range(4)]
        self.assertEqual(runner.main(["--run"]), 1)
        self.assertEqual(self.report()["summary"]["model_consistency"], "unconfirmed")

    def test_model_drift_and_secret_redaction(self):
        sensitive = json.dumps({"answer": "private-test-token https://example.invalid/v1",
                                "citations": [], "insufficient_evidence": True})
        self.transport.side_effect = [reply(sensitive), reply(answer(), "different-version"),
                                      reply(answer()), reply(answer())]
        self.assertEqual(runner.main(["--run"]), 1)
        self.assertEqual(self.report()["summary"]["model_consistency"], "mismatch")
        self.assertEqual(self.transport.call_count, 4)
        text = self.logs.getvalue() + "".join(p.read_text(encoding="utf-8") for p in self.out.iterdir())
        for term in ("private-test-token", "example.invalid", "Authorization"):
            self.assertNotIn(term, text)

    def test_interruption_preserves_progress_and_blocks_a_second_run(self):
        self.transport.side_effect = [reply(answer()), KeyboardInterrupt()]
        self.assertEqual(runner.main(["--run"]), 130)
        report = self.report()
        self.assertFalse(report["complete"])
        self.assertEqual(report["summary"]["unresolved_attempts"], 1)
        self.assertEqual(report["summary"]["initial_requests"], 2)
        self.assertEqual(report["cases"][1]["attempts"][0]["validation"], "interrupted")
        self.assertEqual(report["cases"][0]["answer"], "Synthetic example [source1].")
        self.assertEqual(runner.main(["--run"]), 2)
        self.assertEqual(self.transport.call_count, 2)


if __name__ == "__main__":
    unittest.main()
