"""Compose the application services. The medical index is owned by rag.service."""

import os
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from threading import Thread
from typing import BinaryIO, Callable, Protocol

from dotenv import load_dotenv

from shared.cancellation import CancellationToken

from app.demo import DemoDocumentModel
from app.mock_rag import MockRAGService
from app.model_client import QwenClient
from document.service import DocumentService
from document.service_v2 import DocumentSummaryServiceV2
from shared.contracts import AnswerResult, ErrorInfo, Evidence, RetrievalResult, SummaryResult


class RAG(Protocol):
    def answer_question(
        self,
        query: str,
        response_language: str | None = None,
        cancellation_token: CancellationToken | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> AnswerResult: ...
    def search_medical_knowledge(self, query: str, top_k: int = 5) -> RetrievalResult: ...
    def get_source_evidence(self, source_id: str) -> Evidence | None: ...


_MESSAGES = {
    "INVALID_INPUT": "请检查输入内容。",
    "INDEX_UNAVAILABLE": "医学知识库尚未就绪，请检查 RAG 服务与索引。",
    "MODEL_TIMEOUT": "模型响应超时，请稍后重试。",
    "MODEL_OUTPUT_INVALID": "回答的引用无法与本次证据对应，请重试。",
    "GENERATION_CANCELLED": "已停止生成。",
    "INTERNAL_ERROR": "处理失败，请稍后重试。",
}


class BackendError(Exception):
    def __init__(self, code: str):
        super().__init__(_MESSAGES[code])
        self.code = code

    def info(self) -> ErrorInfo:
        return {"code": self.code, "message": str(self), "retryable": self.code != "INVALID_INPUT"}


def cited_evidence(answer: AnswerResult) -> list[Evidence]:
    """Return cited sources in citation order. Reject ambiguous or missing IDs."""
    if answer["status"] != "ok":
        return []
    try:
        evidence = answer["evidence"]
        by_id = {item["source_id"]: item for item in evidence}
        citations = answer["citations"]
        if (not isinstance(citations, list) or not citations or len(by_id) != len(evidence)
                or not all(isinstance(item, str) and item for item in citations)):
            raise BackendError("MODEL_OUTPUT_INVALID")
        sources = [by_id[source_id] for source_id in dict.fromkeys(citations)]
        for source in sources:
            if (type(source["page"]) is not int or source["page"] < 1
                    or not source["document_title"].strip() or not source["text"].strip()):
                raise BackendError("MODEL_OUTPUT_INVALID")
        return sources
    except (AttributeError, KeyError, TypeError):
        raise BackendError("MODEL_OUTPUT_INVALID") from None


@dataclass
class AppBackend:
    rag: RAG | None
    documents: DocumentService
    documents_v2: DocumentSummaryServiceV2 | None = None

    def _knowledge_base(self) -> RAG:
        if self.rag is None:
            raise BackendError("INDEX_UNAVAILABLE")
        return self.rag

    def answer_question(
        self,
        query: str,
        response_language: str | None = None,
        cancellation_token: CancellationToken | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> AnswerResult:
        start = perf_counter()
        try:
            if not isinstance(query, str) or not query.strip():
                raise BackendError("INVALID_INPUT")
            result = self._knowledge_base().answer_question(
                query.strip(),
                response_language=response_language,
                cancellation_token=cancellation_token,
                on_delta=on_delta,
            )
            cited_evidence(result)
            return result
        except BackendError as exc:
            error = exc.info()
        except TimeoutError:
            error = BackendError("MODEL_TIMEOUT").info()
        except OSError:
            error = BackendError("INDEX_UNAVAILABLE").info()
        except Exception:
            error = BackendError("INTERNAL_ERROR").info()
        return {
            "status": "error", "answer": "", "citations": [], "evidence": [],
            "insufficient_evidence": False, "error": error,
            "latency_ms": (perf_counter() - start) * 1000,
        }

    def search_medical_knowledge(self, query: str, top_k: int = 5) -> RetrievalResult:
        start = perf_counter()
        query = query.strip() if isinstance(query, str) else ""
        try:
            if not query or type(top_k) is not int or not 1 <= top_k <= 20:
                raise BackendError("INVALID_INPUT")
            return self._knowledge_base().search_medical_knowledge(query, top_k)
        except BackendError as exc:
            error = exc.info()
        except OSError:
            error = BackendError("INDEX_UNAVAILABLE").info()
        except Exception:
            error = BackendError("INTERNAL_ERROR").info()
        return {"status": "error", "query": query, "evidence": [], "error": error,
                "latency_ms": (perf_counter() - start) * 1000}

    def get_source_evidence(self, source_id: str) -> Evidence | None:
        if not isinstance(source_id, str) or not source_id.strip():
            raise BackendError("INVALID_INPUT")
        try:
            return self._knowledge_base().get_source_evidence(source_id.strip())
        except BackendError:
            raise
        except OSError:
            raise BackendError("INDEX_UNAVAILABLE") from None
        except Exception:
            raise BackendError("INTERNAL_ERROR") from None

    def summarize_document(self, file: bytes | BinaryIO, filename: str = "uploaded.pdf", response_language: str | None = None) -> SummaryResult:
        started = perf_counter()
        try:
            return self.documents.summarize_document(file, filename, response_language=response_language)
        except TimeoutError:
            code = "MODEL_TIMEOUT"
        except Exception:
            code = "INTERNAL_ERROR"
        return {"status": "error", "document_title": "", "summary": "", "key_points": [],
                "latency_ms": (perf_counter() - started) * 1000, "error": BackendError(code).info()}

    def summarize_document_v2_with_metrics(
        self,
        file: bytes | BinaryIO,
        filename: str = "uploaded.pdf",
        response_language: str | None = None,
    ) -> tuple[SummaryResult, dict]:
        started = perf_counter()
        if self.documents_v2 is None:
            legacy = self.summarize_document(file, filename, response_language)
            return legacy, {
                "strategy": "legacy_fallback",
                "model_calls": None,
                "total_ms": legacy["latency_ms"],
            }
        try:
            return self.documents_v2.summarize_document_with_metrics(
                file, filename, response_language=response_language
            )
        except TimeoutError:
            error = BackendError("MODEL_TIMEOUT").info()
        except Exception:
            error = BackendError("INTERNAL_ERROR").info()
        elapsed = (perf_counter() - started) * 1000
        return {
            "status": "error",
            "document_title": filename,
            "summary": "",
            "key_points": [],
            "latency_ms": elapsed,
            "error": error,
        }, {
            "strategy": "failed",
            "model_calls": 0,
            "total_ms": elapsed,
        }


def _warmup_rag(rag: RAG) -> None:
    try:
        warmup = getattr(rag, "warmup", None)
        if callable(warmup):
            warmup()
    except Exception:
        # A failed background warmup must not prevent the app from opening.
        # The normal request path will return the existing controlled error.
        pass


def build_backend(mock_rag: bool = False) -> AppBackend:
    if mock_rag:
        client = DemoDocumentModel()
    else:
        load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
        client = QwenClient.from_env()
    documents = DocumentService(model_client=client)
    documents_v2 = DocumentSummaryServiceV2(model_client=client)
    if mock_rag:
        return AppBackend(MockRAGService(), documents, documents_v2)
    try:
        from rag.service import RAGService

        rag = RAGService(model_client=client, index_dir=os.getenv("INDEX_DIR", "data/index"))
    except (ImportError, OSError, RuntimeError):
        # FAISS can raise RuntimeError while opening an index. Keep PDF processing available.
        rag = None
    if rag is not None:
        Thread(
            target=_warmup_rag,
            args=(rag,),
            name="mediassist-rag-warmup",
            daemon=True,
        ).start()
    return AppBackend(rag, documents, documents_v2)
