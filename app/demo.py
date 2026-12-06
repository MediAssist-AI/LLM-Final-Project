"""Offline document fixture. Quotes page text and never contacts a provider."""
import json
from functools import lru_cache

import pymupdf

from shared.contracts import GenerationConfig, GenerationResult, Message


class DemoDocumentModel:
    def generate(self, messages: list[Message], config: GenerationConfig | None = None) -> GenerationResult:
        pages = json.loads(messages[-1]["content"])["pages"]
        points = [{"text": p["text"].strip()[:180], "pages": [p["page"]]} for p in pages]
        payload = {"summary": "离线演示按页摘录原文，供核对页码。", "key_points": points}
        return {"status": "ok", "model": "demo-extract", "text": json.dumps(payload, ensure_ascii=False),
                "latency_ms": 0.0, "error": None}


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
