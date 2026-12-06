"""JSON-serializable service contracts from docs/INTERFACE_SPEC.md §3."""

from typing import Literal, Protocol, TypedDict


Status = Literal["ok", "insufficient_evidence", "out_of_scope", "urgent", "error"]


class ErrorInfo(TypedDict):
    code: str
    message: str
    retryable: bool


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class GenerationConfig(TypedDict, total=False):
    temperature: float
    max_tokens: int
    timeout_s: float


class GenerationResult(TypedDict):
    status: Literal["ok", "error"]
    text: str
    model: str
    latency_ms: float
    error: ErrorInfo | None


class Evidence(TypedDict):
    source_id: str
    document_id: str
    document_title: str
    source_organization: str | None
    source_url: str | None
    page: int
    section_title: str | None
    text: str
    score: float | None


class RetrievalResult(TypedDict):
    status: Literal["ok", "insufficient_evidence", "error"]
    query: str
    evidence: list[Evidence]
    latency_ms: float
    error: ErrorInfo | None


class AnswerResult(TypedDict):
    status: Status
    answer: str
    evidence: list[Evidence]
    citations: list[str]
    insufficient_evidence: bool
    latency_ms: float
    error: ErrorInfo | None


class SummaryItem(TypedDict):
    text: str
    pages: list[int]


class SummaryResult(TypedDict):
    status: Literal["ok", "error"]
    document_title: str
    summary: str
    key_points: list[SummaryItem]
    latency_ms: float
    error: ErrorInfo | None


class ModelClient(Protocol):
    def generate(
        self, messages: list[Message], config: GenerationConfig | None = None
    ) -> GenerationResult: ...
