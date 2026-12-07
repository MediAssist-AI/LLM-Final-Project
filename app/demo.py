"""Offline document fixture. Quotes page text and never contacts a provider."""

import json
from functools import lru_cache

import pymupdf

from shared.contracts import GenerationConfig, GenerationResult, Message


class DemoDocumentModel:
    """Return deterministic, source-quoted output for both legacy and V2 prompts."""

    def generate(
        self,
        messages: list[Message],
        config: GenerationConfig | None = None,
    ) -> GenerationResult:
        system = messages[0]["content"]
        payload = json.loads(messages[-1]["content"])

        if "MAP MODE" in system:
            pages = payload["pages"]
            facts = []
            for page in pages:
                text = (page.get("content") or page.get("text") or "").strip()
                if text:
                    facts.append({
                        "text": text[:180],
                        "pages": [page["page"]],
                        "kind": "concept",
                    })
            response = {
                "chunk_summary": "Offline demonstration: extracted text from this part of the sample.",
                "facts": facts[:6],
            }
        elif "SYNTHESIS MODE" in system:
            facts = []
            for chunk in payload.get("extracted_chunk_notes", []):
                facts.extend(chunk.get("facts", []))
            points = []
            seen = set()
            for fact in facts:
                text = fact.get("text", "").strip()
                pages = fact.get("pages", [])
                if text and text not in seen and pages:
                    seen.add(text)
                    points.append({"text": text[:180], "pages": pages})
            response = {
                "summary": "### Offline demonstration\nThis is a deterministic sample summary assembled from the supplied PDF text. It is not a model-generated analysis.",
                "key_points": points[:12] or [{"text": "No selectable text was extracted.", "pages": [1]}],
            }
        else:
            pages = payload["pages"]
            points = []
            for page in pages:
                text = (page.get("content") or page.get("text") or "").strip()
                if text:
                    points.append({"text": text[:180], "pages": [page["page"]]})
            response = {
                "summary": "### Offline demonstration\nThis is a deterministic sample summary based on the selectable text in the uploaded PDF. It is not a model-generated analysis.",
                "key_points": points[:12] or [{"text": "No selectable text was extracted.", "pages": [1]}],
            }

        return {
            "status": "ok",
            "model": "demo-extract",
            "text": json.dumps(response, ensure_ascii=False),
            "latency_ms": 0.0,
            "error": None,
        }


@lru_cache(maxsize=1)
def sample_pdf() -> bytes:
    with pymupdf.open() as doc:
        for title, sentence in [
            ("阅读资料", "示例读者把不熟悉的术语记在阅读卡上。"),
            ("核对原文", "阅读卡记录资料名称和物理页码，便于回到原文。"),
        ]:
            page = doc.new_page()
            page.insert_text((60, 80), title, fontname="china-s", fontsize=20)
            page.insert_text((60, 130), sentence, fontname="china-s", fontsize=13)
        return doc.tobytes()
