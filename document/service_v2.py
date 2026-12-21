"""Faster, page-grounded PDF summarization with bounded parallel map-reduce."""

from __future__ import annotations

import json
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PureWindowsPath
from threading import Lock
from time import perf_counter
import math
from typing import BinaryIO

from shared.contracts import ErrorInfo, ModelClient, SummaryItem, SummaryResult
from shared.limits import MAX_PDF_PAGES, MAX_PDF_UPLOAD_BYTES, PDF_COPY_CHUNK_BYTES

from document.extraction_v2 import (
    ExtractedPage,
    PDFExtractionError,
    extract_pdf_pages,
    split_page_content,
)
from document.prompts_v2 import (
    direct_messages,
    map_messages,
    synthesis_messages,
)

UploadSource = bytes | BinaryIO

# One call for small/medium PDFs. Larger files are split by page-aware text
# segments and summarized in parallel before a single whole-document synthesis.
DIRECT_MAX_CHARS = 24_000
MAP_CHUNK_CHARS = 20_000
MAP_MAX_TOKENS = 1_200
FINAL_MAX_TOKENS = 2_600
SYNTHESIS_MAX_TOKENS = 2_000
MAX_KEY_POINTS = 12
DEFAULT_MAX_WORKERS = 3


class _DocumentError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False):
        self.info: ErrorInfo = {
            "code": code,
            "message": message,
            "retryable": retryable,
        }
        super().__init__(message)


def _upload_size(file: UploadSource) -> int:
    if isinstance(file, bytes):
        return len(file)
    if not all(hasattr(file, name) for name in ("read", "seek", "tell")):
        raise _DocumentError("PDF_INVALID", "请上传有效的 PDF 文件。")
    try:
        position = file.tell()
        file.seek(0, 2)
        size = file.tell()
        file.seek(position)
    except (OSError, ValueError, AttributeError) as exc:
        raise _DocumentError("PDF_INVALID", "无法读取上传文件。") from exc
    if not isinstance(size, int) or size < 0:
        raise _DocumentError("PDF_INVALID", "无法读取上传文件大小。")
    return size


def _read_prefix(file: UploadSource, length: int = 1024) -> bytes:
    if isinstance(file, bytes):
        return file[:length]
    try:
        position = file.tell()
        file.seek(0)
        prefix = file.read(length)
        file.seek(position)
    except (OSError, ValueError, AttributeError) as exc:
        raise _DocumentError("PDF_INVALID", "无法读取上传文件。") from exc
    if not isinstance(prefix, bytes):
        raise _DocumentError("PDF_INVALID", "上传文件必须为二进制 PDF。")
    return prefix


def _stage_upload(file: UploadSource, destination: Path) -> None:
    try:
        with destination.open("wb") as output:
            if isinstance(file, bytes):
                output.write(file)
            else:
                position = file.tell()
                try:
                    file.seek(0)
                    shutil.copyfileobj(file, output, length=PDF_COPY_CHUNK_BYTES)
                finally:
                    file.seek(position)
    except OSError as exc:
        raise _DocumentError(
            "PDF_STORAGE_UNAVAILABLE",
            "服务器临时存储空间不足，无法处理该 PDF 文件。",
        ) from exc
    except (ValueError, AttributeError) as exc:
        raise _DocumentError("PDF_INVALID", "无法暂存上传的 PDF 文件。") from exc


def _build_chunks(pages: list[ExtractedPage], max_chars: int) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    current: list[dict] = []
    current_size = 0

    for page in pages:
        for segment in split_page_content(page, max_chars):
            entry = {"page": page.page, "content": segment}
            size = len(segment)
            if current and current_size + size > max_chars:
                chunks.append(current)
                current = []
                current_size = 0
            current.append(entry)
            current_size += size
    if current:
        chunks.append(current)
    return chunks


def _parse_json_object(text: str) -> dict:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty model response")
    candidate = text.strip()
    fence = chr(96) * 3
    if candidate.startswith(fence):
        lines = candidate.splitlines()
        if lines and lines[0].strip().startswith(fence):
            lines = lines[1:]
        if lines and lines[-1].strip() == fence:
            lines = lines[:-1]
        candidate = "\n".join(lines)

    decoder = json.JSONDecoder()
    for index, character in enumerate(candidate):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(candidate[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("no valid JSON object in model response")


def _normalise_point(text: str) -> str:
    return "".join(character.casefold() for character in text if character.isalnum())


def _validate_pages(value: object, allowed_pages: set[int]) -> list[int]:
    if not isinstance(value, list) or not value:
        raise ValueError("citation pages must be a non-empty list")
    if any(type(page) is not int or page not in allowed_pages for page in value):
        raise ValueError("citation page is outside the extracted PDF pages")
    return sorted(set(value))


def _parse_final(text: str, allowed_pages: set[int]) -> tuple[str, list[SummaryItem]]:
    payload = _parse_json_object(text)
    summary = payload.get("summary")
    points = payload.get("key_points")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("summary must be a non-empty string")
    if not isinstance(points, list) or not points:
        raise ValueError("key_points must be a non-empty list")

    validated: list[SummaryItem] = []
    seen: set[str] = set()
    for point in points:
        if not isinstance(point, dict):
            raise ValueError("each key point must be an object")
        statement = point.get("text")
        if not isinstance(statement, str) or not statement.strip():
            raise ValueError("key point text must be non-empty")
        pages = _validate_pages(point.get("pages"), allowed_pages)
        normalised = _normalise_point(statement)
        if not normalised or normalised in seen:
            continue
        seen.add(normalised)
        validated.append({"text": statement.strip(), "pages": pages})
        if len(validated) >= MAX_KEY_POINTS:
            break

    if not validated:
        raise ValueError("no distinct valid key points")
    return summary.strip(), validated


def _parse_map(text: str, allowed_pages: set[int]) -> dict:
    payload = _parse_json_object(text)
    chunk_summary = payload.get("chunk_summary")
    facts = payload.get("facts")
    if not isinstance(chunk_summary, str) or not isinstance(facts, list):
        raise ValueError("invalid map output")
    validated_facts: list[dict] = []
    seen: set[str] = set()
    for fact in facts:
        if not isinstance(fact, dict):
            raise ValueError("invalid fact")
        statement = fact.get("text")
        if not isinstance(statement, str) or not statement.strip():
            raise ValueError("empty fact")
        pages = _validate_pages(fact.get("pages"), allowed_pages)
        normalised = _normalise_point(statement)
        if not normalised or normalised in seen:
            continue
        seen.add(normalised)
        kind = fact.get("kind", "other")
        if kind not in {"method", "result", "concept", "limitation", "other"}:
            kind = "other"
        validated_facts.append(
            {"text": statement.strip(), "pages": pages, "kind": kind}
        )
        if len(validated_facts) >= 6:
            break
    return {
        "chunk_summary": chunk_summary.strip(),
        "facts": validated_facts,
    }


class DocumentSummaryServiceV2:
    """Request-scoped V2 PDF summary service.

    The public result remains compatible with SummaryResult. The detailed
    method additionally returns non-sensitive timing/call-count diagnostics.
    """

    def __init__(
        self,
        model_client: ModelClient,
        *,
        max_bytes: int = MAX_PDF_UPLOAD_BYTES,
        max_pages: int = MAX_PDF_PAGES,
        max_workers: int = DEFAULT_MAX_WORKERS,
    ):
        if type(max_workers) is not int or not 1 <= max_workers <= 4:
            raise ValueError("max_workers must be an integer between 1 and 4")
        self.model_client = model_client
        self.max_bytes = max_bytes
        self.max_pages = max_pages
        self.max_workers = max_workers

    def summarize_document(
        self,
        file: UploadSource,
        filename: str = "uploaded.pdf",
        response_language: str | None = None,
    ) -> SummaryResult:
        result, _ = self.summarize_document_with_metrics(
            file, filename, response_language=response_language
        )
        return result

    def summarize_document_with_metrics(
        self,
        file: UploadSource,
        filename: str = "uploaded.pdf",
        response_language: str | None = None,
    ) -> tuple[SummaryResult, dict]:
        started = perf_counter()
        title = PureWindowsPath(filename).name if isinstance(filename, str) else ""
        result: SummaryResult = {
            "status": "error",
            "document_title": title,
            "summary": "",
            "key_points": [],
            "latency_ms": 0.0,
            "error": None,
        }
        generation_started = None
        metrics = {
            "strategy": "not_started",
            "extraction_ms": 0.0,
            "generation_wall_ms": 0.0,
            "model_latency_ms_sum": 0.0,
            "model_wall_ms_sum": 0.0,
            "model_output_chars_sum": 0,
            "model_calls": 0,
            "model_calls_planned": 0,
            "model_call_details": [],
            "chunk_count": 0,
            "total_ms": 0.0,
        }
        call_lock = Lock()

        def invoke_model(stage: str, messages: list, config: dict) -> dict:
            """Call the provider once and record the real outcome, including failures."""
            call_started = perf_counter()
            prompt_chars = sum(
                len(message.get("content", ""))
                for message in messages
                if isinstance(message, dict)
            )
            response = None
            reported_latency = None
            output_chars = 0
            status = "exception"
            error_code = None
            with call_lock:
                metrics["model_calls"] += 1
            try:
                response = self.model_client.generate(messages, config)
                if isinstance(response, dict):
                    reported_latency = response.get("latency_ms")
                    output_text = response.get("text")
                    output_chars = len(output_text) if isinstance(output_text, str) else 0
                    status = str(response.get("status", "unknown"))
                    if status == "error":
                        error = response.get("error") or {}
                        error_code = error.get("code") if isinstance(error, dict) else None
                return response
            except Exception as exc:
                error_code = type(exc).__name__
                raise
            finally:
                wall_ms = (perf_counter() - call_started) * 1000
                try:
                    reported_ms = float(reported_latency)
                    if not math.isfinite(reported_ms) or reported_ms < 0:
                        reported_ms = wall_ms
                except (TypeError, ValueError):
                    reported_ms = wall_ms
                with call_lock:
                    metrics["model_latency_ms_sum"] += reported_ms
                    metrics["model_wall_ms_sum"] += wall_ms
                    metrics["model_output_chars_sum"] += output_chars
                    metrics["model_call_details"].append({
                        "stage": stage,
                        "status": status,
                        "wall_ms": round(wall_ms, 1),
                        "reported_latency_ms": round(reported_ms, 1),
                        "prompt_chars": prompt_chars,
                        "output_chars": output_chars,
                        "max_tokens": config.get("max_tokens"),
                        "error_code": error_code,
                    })

        try:
            if not title or not title.lower().endswith(".pdf"):
                raise _DocumentError("PDF_INVALID", "请上传有效的 PDF 文件。")
            size = _upload_size(file)
            if size <= 0:
                raise _DocumentError("PDF_INVALID", "请上传非空 PDF 文件。")
            if size > self.max_bytes:
                raise _DocumentError(
                    "PDF_TOO_LARGE", f"文件超过 {self.max_bytes:,} 字节限制。"
                )
            if b"%PDF-" not in _read_prefix(file):
                raise _DocumentError("PDF_INVALID", "未识别到 PDF 文件签名。")

            try:
                temp_dir = tempfile.TemporaryDirectory(prefix="mediassist-pdf-v2-")
            except OSError as exc:
                raise _DocumentError(
                    "PDF_STORAGE_UNAVAILABLE",
                    "服务器临时存储空间不足，无法处理该 PDF 文件。",
                ) from exc

            try:
                pdf_path = Path(temp_dir.name) / "uploaded.pdf"
                _stage_upload(file, pdf_path)
                try:
                    staged_size = pdf_path.stat().st_size
                except OSError as exc:
                    raise _DocumentError(
                        "PDF_STORAGE_UNAVAILABLE",
                        "服务器临时存储空间不足，无法处理该 PDF 文件。",
                    ) from exc
                if staged_size != size:
                    raise _DocumentError(
                        "PDF_INVALID", "上传文件暂存不完整，请重新上传。"
                    )

                extraction_started = perf_counter()
                try:
                    pages = extract_pdf_pages(pdf_path, self.max_pages)
                except PDFExtractionError as exc:
                    raise _DocumentError(exc.code, exc.message) from exc
                metrics["extraction_ms"] = (perf_counter() - extraction_started) * 1000
            finally:
                try:
                    temp_dir.cleanup()
                except OSError:
                    pass

            pages_without_text = [
                page.page for page in pages if not page.content.strip()
            ]
            metrics["pages_without_text"] = pages_without_text
            page_payload = [
                {"page": page.page, "content": page.content}
                for page in pages if page.content.strip()
            ]
            total_chars = sum(len(item["content"]) for item in page_payload)
            allowed_pages = {item["page"] for item in page_payload}
            generation_started = perf_counter()

            if total_chars <= DIRECT_MAX_CHARS:
                metrics["strategy"] = "direct"
                metrics["chunk_count"] = 1
                metrics["model_calls_planned"] = 1
                generation = invoke_model(
                    "direct",
                    direct_messages(title, page_payload, response_language, pages_without_text),
                    {"max_tokens": FINAL_MAX_TOKENS},
                )
                if generation["status"] == "error":
                    error = generation.get("error") or {}
                    raise _DocumentError(
                        error.get("code", "MODEL_UNAVAILABLE"),
                        error.get("message", "模型服务暂时不可用。"),
                        bool(error.get("retryable", False)),
                    )
                summary, key_points = _parse_final(generation["text"], allowed_pages)
            else:
                metrics["strategy"] = "parallel_map_reduce"
                chunks = _build_chunks(pages, MAP_CHUNK_CHARS)
                metrics["chunk_count"] = len(chunks)
                metrics["model_calls_planned"] = len(chunks) + 1
                mapped: list[dict | None] = [None] * len(chunks)
                errors: list[_DocumentError] = []

                def run_map(index: int, chunk: list[dict]) -> tuple[int, dict]:
                    chunk_pages = {item["page"] for item in chunk}
                    generation = invoke_model(
                        f"map_{index + 1}",
                        map_messages(title, index + 1, len(chunks), chunk, response_language),
                        {"max_tokens": MAP_MAX_TOKENS},
                    )
                    if generation["status"] == "error":
                        error = generation.get("error") or {}
                        raise _DocumentError(
                            error.get("code", "MODEL_UNAVAILABLE"),
                            error.get("message", "模型服务暂时不可用。"),
                            bool(error.get("retryable", False)),
                        )
                    parsed = _parse_map(generation["text"], chunk_pages)
                    return index, parsed

                with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                    futures = [
                        executor.submit(run_map, index, chunk)
                        for index, chunk in enumerate(chunks)
                    ]
                    for future in futures:
                        try:
                            index, parsed = future.result()
                            mapped[index] = parsed
                        except _DocumentError as exc:
                            errors.append(exc)
                        except (ValueError, TypeError, KeyError):
                            errors.append(
                                _DocumentError(
                                    "MODEL_OUTPUT_INVALID",
                                    "模型摘要格式或引用页码无效，请重试。",
                                )
                            )
                if errors:
                    raise errors[0]

                mapped_chunks = [item for item in mapped if item is not None]
                generation = invoke_model(
                    "synthesis",
                    synthesis_messages(
                        title, mapped_chunks, pages_without_text, response_language
                    ),
                    {"max_tokens": SYNTHESIS_MAX_TOKENS},
                )
                if generation["status"] == "error":
                    error = generation.get("error") or {}
                    raise _DocumentError(
                        error.get("code", "MODEL_UNAVAILABLE"),
                        error.get("message", "模型服务暂时不可用。"),
                        bool(error.get("retryable", False)),
                    )
                summary, key_points = _parse_final(generation["text"], allowed_pages)

            metrics["generation_wall_ms"] = (perf_counter() - generation_started) * 1000

            if pages_without_text:
                warning = (
                    "### Extraction note\n"
                    "Selectable text was not available on physical page(s) "
                    + ", ".join(str(page) for page in pages_without_text)
                    + "; image-only content on those pages was not analyzed."
                )
                summary = summary.rstrip() + "\n\n" + warning

            result.update(
                status="ok",
                summary=summary,
                key_points=key_points,
                error=None,
            )
        except _DocumentError as exc:
            result["error"] = exc.info
        except TimeoutError:
            result["error"] = {
                "code": "MODEL_TIMEOUT",
                "message": "模型请求超时，请重试。",
                "retryable": True,
            }
        except (ValueError, TypeError, KeyError):
            result["error"] = {
                "code": "MODEL_OUTPUT_INVALID",
                "message": "模型摘要格式或引用页码无效，请重试。",
                "retryable": False,
            }
        except OSError:
            result["error"] = {
                "code": "MODEL_UNAVAILABLE",
                "message": "暂时无法连接模型服务。",
                "retryable": True,
            }
        except Exception:
            result["error"] = {
                "code": "INTERNAL_ERROR",
                "message": "PDF 摘要处理失败，请稍后重试。",
                "retryable": False,
            }

        if generation_started is not None and metrics["generation_wall_ms"] == 0.0:
            metrics["generation_wall_ms"] = (perf_counter() - generation_started) * 1000

        total_ms = (perf_counter() - started) * 1000
        metrics["total_ms"] = total_ms
        result["latency_ms"] = total_ms
        return result, metrics
