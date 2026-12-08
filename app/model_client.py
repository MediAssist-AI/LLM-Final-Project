"""Shared Qwen client for OpenAI-compatible chat completions."""

import json
import math
import os
from dataclasses import dataclass, field
from http.client import HTTPException
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from typing import Callable

from shared.cancellation import CancellationToken
from shared.contracts import GenerationConfig, GenerationResult, Message


@dataclass(frozen=True)
class QwenClient:
    base_url: str
    model: str
    api_key: str = field(default="", repr=False)
    timeout_s: float = 60.0

    @classmethod
    def from_env(cls) -> "QwenClient":
        try:
            timeout_s = float(os.getenv("QWEN_TIMEOUT_S", "60"))
        except ValueError:
            timeout_s = float("nan")
        return cls(
            base_url=os.getenv("QWEN_BASE_URL", "").strip(),
            model=os.getenv("QWEN_MODEL", "").strip(),
            api_key=os.getenv("QWEN_API_KEY", "").strip(),
            timeout_s=timeout_s,
        )

    def generate(
        self, messages: list[Message], config: GenerationConfig | None = None
    ) -> GenerationResult:
        started = perf_counter()

        def fail(code: str, message: str, retryable: bool = False) -> GenerationResult:
            return {
                "status": "error",
                "text": "",
                "model": self.model,
                "latency_ms": (perf_counter() - started) * 1000,
                "error": {"code": code, "message": message, "retryable": retryable},
            }

        if not messages or not all(
            isinstance(item, dict)
            and item.get("role") in ("system", "user", "assistant")
            and isinstance(item.get("content"), str)
            and item["content"].strip()
            for item in messages
        ):
            return fail("INVALID_INPUT", "请提供有效的消息与正文。")
        config = config or {}
        temperature = config.get("temperature", 0.1)
        max_tokens = config.get("max_tokens", 1024)
        timeout = config.get("timeout_s", self.timeout_s)
        if type(max_tokens) is not int or max_tokens < 1:
            return fail("INVALID_INPUT", "max_tokens 需要为正整数。")
        if not isinstance(temperature, (float, int)) or not 0 <= temperature <= 2:
            return fail("INVALID_INPUT", "temperature 需要介于 0 与 2 之间。")
        if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            code = "INVALID_INPUT" if "timeout_s" in config else "MODEL_UNAVAILABLE"
            return fail(code, "模型请求超时设置需要为有限正数。")

        try:
            endpoint = urlsplit(self.base_url)
            if not self.model or endpoint.scheme not in ("http", "https") or not endpoint.hostname:
                return fail("MODEL_UNAVAILABLE", "请配置模型服务地址和模型 ID。")
            if endpoint.query or endpoint.fragment or endpoint.username or endpoint.password:
                return fail("MODEL_UNAVAILABLE", "请检查模型服务地址。")
            payload = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            request = Request(
                self.base_url.rstrip("/") + "/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            if self.api_key:
                request.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
            with urlopen(request, timeout=timeout) as response:
                body = response.read()
        except HTTPError as error:
            if error.code == 429:
                return fail("MODEL_RATE_LIMIT", "模型服务已限流，请稍后重试。", True)
            if error.code in (408, 504):
                return fail("MODEL_TIMEOUT", "模型请求超时，请重试。", True)
            return fail("MODEL_UNAVAILABLE", "模型服务未接受请求，请检查服务配置。", error.code >= 500)
        except TimeoutError:
            return fail("MODEL_TIMEOUT", "模型请求超时，请重试。", True)
        except URLError as error:
            if isinstance(error.reason, TimeoutError):
                return fail("MODEL_TIMEOUT", "模型请求超时，请重试。", True)
            return fail("MODEL_UNAVAILABLE", "暂时无法连接模型服务。", True)
        except (ValueError, HTTPException, OSError):
            return fail("MODEL_UNAVAILABLE", "模型连接失败，请检查服务配置。")

        try:
            result = json.loads(body)
            text = result["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError("empty model output")
            model = result.get("model", self.model)
            if not isinstance(model, str) or not model.strip():
                raise ValueError("invalid model ID")
        except (TypeError, ValueError, KeyError, IndexError):
            return fail("MODEL_OUTPUT_INVALID", "模型服务返回的内容格式无效。")
        return {
            "status": "ok",
            "text": text,
            "model": model,
            "latency_ms": (perf_counter() - started) * 1000,
            "error": None,
        }


    def generate_stream(
        self,
        messages: list[Message],
        config: GenerationConfig | None = None,
        *,
        cancellation_token: CancellationToken | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> GenerationResult:
        """Generate an OpenAI-compatible SSE response with cooperative cancellation.

        The ordinary generate() method remains unchanged for document workflows.
        Closing the active HTTP response on cancellation stops local waiting and
        asks an SSE-capable provider to stop sending/generating the response.
        """
        started = perf_counter()

        def fail(code: str, message: str, retryable: bool = False) -> GenerationResult:
            return {
                "status": "error",
                "text": "",
                "model": self.model,
                "latency_ms": (perf_counter() - started) * 1000,
                "error": {"code": code, "message": message, "retryable": retryable},
            }

        def cancelled() -> GenerationResult:
            return fail("GENERATION_CANCELLED", "Generation was stopped.", False)

        def success(text: str, model: str) -> GenerationResult:
            if not isinstance(text, str) or not text.strip():
                return fail("MODEL_OUTPUT_INVALID", "模型服务返回的内容格式无效。")
            if not isinstance(model, str) or not model.strip():
                return fail("MODEL_OUTPUT_INVALID", "模型服务返回的内容格式无效。")
            return {
                "status": "ok",
                "text": text,
                "model": model,
                "latency_ms": (perf_counter() - started) * 1000,
                "error": None,
            }

        if cancellation_token is not None and cancellation_token.is_cancelled:
            return cancelled()
        if not messages or not all(
            isinstance(item, dict)
            and item.get("role") in ("system", "user", "assistant")
            and isinstance(item.get("content"), str)
            and item["content"].strip()
            for item in messages
        ):
            return fail("INVALID_INPUT", "请提供有效的消息与正文。")

        config = config or {}
        temperature = config.get("temperature", 0.1)
        max_tokens = config.get("max_tokens", 1024)
        timeout = config.get("timeout_s", self.timeout_s)
        if type(max_tokens) is not int or max_tokens < 1:
            return fail("INVALID_INPUT", "max_tokens 需要为正整数。")
        if not isinstance(temperature, (float, int)) or not 0 <= temperature <= 2:
            return fail("INVALID_INPUT", "temperature 需要介于 0 与 2 之间。")
        if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            code = "INVALID_INPUT" if "timeout_s" in config else "MODEL_UNAVAILABLE"
            return fail(code, "模型请求超时设置需要为有限正数。")

        response = None
        closer = None
        try:
            endpoint = urlsplit(self.base_url)
            if not self.model or endpoint.scheme not in ("http", "https") or not endpoint.hostname:
                return fail("MODEL_UNAVAILABLE", "请配置模型服务地址和模型 ID。")
            if endpoint.query or endpoint.fragment or endpoint.username or endpoint.password:
                return fail("MODEL_UNAVAILABLE", "请检查模型服务地址。")

            payload = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": True,
            }
            request = Request(
                self.base_url.rstrip("/") + "/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream",
                },
                method="POST",
            )
            if self.api_key:
                request.add_unredirected_header("Authorization", f"Bearer {self.api_key}")

            response = urlopen(request, timeout=timeout)
            if cancellation_token is not None:
                closer = response.close
                cancellation_token.register_closer(closer)

            parts: list[str] = []
            served_model = self.model
            while True:
                if cancellation_token is not None and cancellation_token.is_cancelled:
                    return cancelled()

                line = response.readline()
                if not line:
                    break
                stripped = line.strip()
                if not stripped:
                    continue

                if stripped.startswith(b"data:"):
                    data = stripped[5:].strip()
                    if data == b"[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except (TypeError, ValueError):
                        return fail("MODEL_OUTPUT_INVALID", "模型服务返回的流式内容格式无效。")

                    event_model = event.get("model")
                    if isinstance(event_model, str) and event_model.strip():
                        served_model = event_model
                    if isinstance(event.get("error"), dict):
                        return fail("MODEL_UNAVAILABLE", "模型服务返回了流式错误。", True)

                    choices = event.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    choice = choices[0]
                    delta = choice.get("delta", {}) if isinstance(choice, dict) else {}
                    piece = delta.get("content") if isinstance(delta, dict) else None
                    if piece is None:
                        continue
                    if not isinstance(piece, str):
                        return fail("MODEL_OUTPUT_INVALID", "模型服务返回的内容格式无效。")
                    parts.append(piece)
                    if on_delta is not None:
                        on_delta(piece)
                    continue

                # Some OpenAI-compatible gateways ignore stream=true and return
                # one ordinary completion JSON object. Accept that response too.
                if stripped.startswith(b"{"):
                    body = stripped + response.read()
                    try:
                        complete = json.loads(body)
                        text = complete["choices"][0]["message"]["content"]
                        model = complete.get("model", self.model)
                    except (TypeError, ValueError, KeyError, IndexError):
                        return fail("MODEL_OUTPUT_INVALID", "模型服务返回的内容格式无效。")
                    if cancellation_token is not None and cancellation_token.is_cancelled:
                        return cancelled()
                    if on_delta is not None and isinstance(text, str):
                        on_delta(text)
                    return success(text, model)

                # Ignore SSE metadata lines such as event:, id:, retry:, and comments.
                if stripped.startswith((b":", b"event:", b"id:", b"retry:")):
                    continue

            if cancellation_token is not None and cancellation_token.is_cancelled:
                return cancelled()
            return success("".join(parts), served_model)

        except HTTPError as error:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                return cancelled()
            if error.code == 429:
                return fail("MODEL_RATE_LIMIT", "模型服务已限流，请稍后重试。", True)
            if error.code in (408, 504):
                return fail("MODEL_TIMEOUT", "模型请求超时，请重试。", True)
            return fail("MODEL_UNAVAILABLE", "模型服务未接受请求，请检查服务配置。", error.code >= 500)
        except TimeoutError:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                return cancelled()
            return fail("MODEL_TIMEOUT", "模型请求超时，请重试。", True)
        except URLError as error:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                return cancelled()
            if isinstance(error.reason, TimeoutError):
                return fail("MODEL_TIMEOUT", "模型请求超时，请重试。", True)
            return fail("MODEL_UNAVAILABLE", "暂时无法连接模型服务。", True)
        except (ValueError, HTTPException, OSError):
            if cancellation_token is not None and cancellation_token.is_cancelled:
                return cancelled()
            return fail("MODEL_UNAVAILABLE", "模型连接失败，请检查服务配置。")
        finally:
            if response is not None:
                if cancellation_token is not None and closer is not None:
                    cancellation_token.unregister_closer(closer)
                try:
                    response.close()
                except Exception:
                    pass
