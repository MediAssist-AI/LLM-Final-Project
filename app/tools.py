"""Run a single evidence tool selected by the visitor."""

from app.backend import AppBackend, BackendError
from shared.contracts import ErrorInfo, Evidence


def run_tool(
    backend: AppBackend, name: str, value: str, top_k: int = 5,
) -> tuple[list[Evidence], ErrorInfo | None]:
    if name == "get_source_evidence":
        hit = backend.get_source_evidence(value)
        return ([hit] if hit else []), None
    if name == "search_medical_knowledge":
        result = backend.search_medical_knowledge(value, top_k)
        return result["evidence"], result["error"]
    raise BackendError("INVALID_INPUT")
