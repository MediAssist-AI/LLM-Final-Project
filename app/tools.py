"""Single-step, user-selected evidence tools. No file or network privileges."""
from app.backend import AppBackend, BackendError
from shared.contracts import Evidence


def run_tool(backend: AppBackend, name: str, value: str, top_k: int = 5) -> tuple[list[Evidence], str]:
    if name == "get_source_evidence":
        hit = backend.get_source_evidence(value)
        return ([hit], "") if hit else ([], "未找到来源。")
    if name == "search_medical_knowledge":
        result = backend.search_medical_knowledge(value, top_k)
        if result["status"] == "error":
            return [], result["error"]["message"] + "（" + result["error"]["code"] + "）"
        return result["evidence"], "" if result["evidence"] else "没有找到支持证据。"
    raise BackendError("INVALID_INPUT")
