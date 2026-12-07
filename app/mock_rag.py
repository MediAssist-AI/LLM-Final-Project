"""Deterministic interface fixture for the opt-in Streamlit demo."""

from shared.contracts import AnswerResult, Evidence, RetrievalResult


DEMO_QUESTION = "示例资料的主题是什么？"
_EVIDENCE: Evidence = {
    "source_id": "demo-p001-c001",
    "document_id": "demo",
    "document_title": "接口测试资料（虚构）",
    "page": 1,
    "text": "这份虚构资料演示如何通过来源编号在界面中核对页码。",
    "source_organization": None,
    "source_url": None,
    "section_title": "来源展示",
    "score": None,
}


class MockRAGService:
    def get_source_evidence(self, source_id: str) -> Evidence | None:
        return _EVIDENCE.copy() if source_id == _EVIDENCE["source_id"] else None

    def search_medical_knowledge(self, query: str, top_k: int = 5) -> RetrievalResult:
        matches = query.strip().rstrip("？?") == DEMO_QUESTION.rstrip("？")
        return {
            "status": "ok" if matches else "insufficient_evidence",
            "query": query,
            "evidence": [_EVIDENCE.copy()] if matches else [],
            "error": None,
            "latency_ms": 0.0,
        }

    def answer_question(self, query: str, response_language: str | None = None) -> AnswerResult:
        retrieval = self.search_medical_knowledge(query)
        matches = bool(retrieval["evidence"])
        return {
            "status": "ok" if matches else "insufficient_evidence",
            "answer": ("【虚构联调数据】示例资料演示如何核对引用页码 [demo-p001-c001]。"
                       if matches else "【虚构联调数据】示例资料没有覆盖这个问题。"),
            "citations": [_EVIDENCE["source_id"]] if matches else [],
            "evidence": retrieval["evidence"],
            "insufficient_evidence": not matches,
            "latency_ms": 0.0,
            "error": None,
        }
