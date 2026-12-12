import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from app.model_client import QwenClient
from shared.cancellation import CancellationToken


class ModelClientTests(unittest.TestCase):
    def setUp(self):
        self.client = QwenClient("https://example.invalid/v1/", "configured-id", "test-token")
        self.messages = [{"role": "user", "content": "synthetic document text"}]
        transport = patch("app.model_client.urlopen")
        self.urlopen = transport.start()
        self.addCleanup(transport.stop)

    def assert_failure(self, result, code, retryable):
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["text"], "")
        self.assertEqual(result["error"]["code"], code)
        self.assertEqual(result["error"]["retryable"], retryable)
        self.assertGreaterEqual(result["latency_ms"], 0.0)
        self.assertTrue(result["error"]["message"])
        for sensitive_value in ("test-token", "synthetic document text", "/private/path"):
            self.assertNotIn(sensitive_value, json.dumps(result, ensure_ascii=False))

    def test_generate_builds_request_and_returns_raw_text_and_served_model(self):
        self.urlopen.return_value = io.BytesIO(json.dumps({
            "model": "served-id",
            "choices": [{"message": {"content": "  raw output  "}}],
        }).encode())
        config = {"temperature": 0.2, "max_tokens": 32, "timeout_s": 4.5}
        result = self.client.generate(self.messages, config)
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://example.invalid/v1/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(json.loads(request.data), {
            "model": "configured-id", "messages": self.messages,
            "temperature": 0.2, "max_tokens": 32,
        })
        self.assertEqual(self.urlopen.call_args.kwargs, {"timeout": 4.5})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["text"], "  raw output  ")
        self.assertEqual(result["model"], "served-id")
        self.assertIsNone(result["error"])
        self.assertGreaterEqual(result["latency_ms"], 0.0)

    def test_unconfigured_service_does_not_open_connection(self):
        with patch.dict(os.environ, {}, clear=True):
            result = QwenClient.from_env().generate(self.messages)
        self.assert_failure(result, "MODEL_UNAVAILABLE", False)
        self.urlopen.assert_not_called()

    def test_direct_and_wrapped_timeouts(self):
        timeout = TimeoutError("test-token /private/path")
        for fault in (timeout, URLError(timeout)):
            with self.subTest(exception=type(fault).__name__):
                self.urlopen.side_effect = fault
                self.assert_failure(self.client.generate(self.messages), "MODEL_TIMEOUT", True)

    def test_rate_limit_omits_provider_error_details(self):
        self.urlopen.side_effect = HTTPError(
            "https://example.invalid/private/path", 429, "test-token", {},
            io.BytesIO(b"synthetic document text"),
        )
        self.assert_failure(self.client.generate(self.messages), "MODEL_RATE_LIMIT", True)


    def test_generate_stream_reads_sse_and_emits_deltas(self):
        pieces = ['{"answer":', '"A supported answer."}']
        events = [
            {"model": "served-id", "choices": [{"delta": {"content": piece}}]}
            for piece in pieces
        ]
        body = "".join(
            "data: " + json.dumps(event) + "\n\n" for event in events
        ) + "data: [DONE]\n\n"
        self.urlopen.return_value = io.BytesIO(body.encode("utf-8"))
        deltas = []

        result = self.client.generate_stream(
            self.messages,
            {"temperature": 0.1, "max_tokens": 64, "timeout_s": 5},
            on_delta=deltas.append,
        )

        request = self.urlopen.call_args.args[0]
        self.assertTrue(json.loads(request.data)["stream"])
        self.assertEqual(deltas, pieces)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["text"], "".join(pieces))
        self.assertEqual(result["model"], "served-id")

    def test_generate_stream_closes_response_when_cancelled(self):
        event = {"choices": [{"delta": {"content": "partial"}}]}
        body = "data: " + json.dumps(event) + "\n\n" + "data: [DONE]\n\n"
        response = io.BytesIO(body.encode("utf-8"))
        self.urlopen.return_value = response
        token = CancellationToken()

        def stop_after_first_piece(piece):
            token.cancel()

        result = self.client.generate_stream(
            self.messages,
            cancellation_token=token,
            on_delta=stop_after_first_piece,
        )

        self.assert_failure(result, "GENERATION_CANCELLED", False)
        self.assertTrue(response.closed)
        self.assertTrue(token.is_cancelled)

    def test_generate_stream_cancelled_before_request_does_not_connect(self):
        token = CancellationToken()
        token.cancel()
        result = self.client.generate_stream(
            self.messages, cancellation_token=token
        )
        self.assert_failure(result, "GENERATION_CANCELLED", False)
        self.urlopen.assert_not_called()

    def test_generate_stream_accepts_non_streaming_gateway_fallback(self):
        text = '{"answer":"complete"}'
        self.urlopen.return_value = io.BytesIO(json.dumps({
            "model": "served-id",
            "choices": [{"message": {"content": text}}],
        }).encode("utf-8"))
        deltas = []

        result = self.client.generate_stream(
            self.messages, on_delta=deltas.append
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["text"], text)
        self.assertEqual(deltas, [text])
        self.assertEqual(result["model"], "served-id")

    def test_missing_content_and_malformed_json(self):
        for document in (b'{"choices": []}', b'synthetic document text'):
            with self.subTest(response=document):
                self.urlopen.return_value = io.BytesIO(document)
                self.assert_failure(self.client.generate(self.messages), "MODEL_OUTPUT_INVALID", False)


if __name__ == "__main__":
    unittest.main()
