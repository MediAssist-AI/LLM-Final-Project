"""Structured, page-aware PDF extraction for the V2 summarizer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf


class PDFExtractionError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ExtractedPage:
    """Content extracted from one physical PDF page."""

    page: int
    text: str
    tables: tuple[str, ...]

    @property
    def content(self) -> str:
        parts = [self.text.strip()] if self.text.strip() else []
        if self.tables:
            parts.append(
                "\n\n".join(
                    f"[Extracted table {index}]\n{table}"
                    for index, table in enumerate(self.tables, start=1)
                )
            )
        return "\n\n".join(parts).strip()


def _inside_bbox(block: tuple, bbox: tuple[float, float, float, float]) -> bool:
    if len(block) < 4:
        return False
    x0, y0, x1, y1 = (float(value) for value in block[:4])
    center_x = (x0 + x1) / 2
    center_y = (y0 + y1) / 2
    left, top, right, bottom = bbox
    return left <= center_x <= right and top <= center_y <= bottom


def _clean_table(rows: list[list[object]]) -> str:
    rendered: list[str] = []
    for row in rows:
        cells = [
            " ".join(str(cell or "").replace("\n", " ").split())
            for cell in row
        ]
        if any(cells):
            rendered.append(" | ".join(cells))
    return "\n".join(rendered)


def _extract_tables(page: pymupdf.Page) -> tuple[list[str], list[tuple[float, float, float, float]]]:
    """Extract table rows where supported; fall back to ordinary page text."""
    try:
        finder = page.find_tables()
        tables = getattr(finder, "tables", [])
    except Exception:
        return [], []

    rendered: list[str] = []
    boxes: list[tuple[float, float, float, float]] = []
    for table in tables:
        try:
            bbox = tuple(float(value) for value in table.bbox)
            rows = table.extract()
            text = _clean_table(rows)
        except Exception:
            continue
        if text:
            rendered.append(text)
            if len(bbox) == 4:
                boxes.append(bbox)  # type: ignore[arg-type]
    return rendered, boxes


def extract_pdf_pages(path: Path, max_pages: int = 30) -> list[ExtractedPage]:
    """Extract selectable text and table structure, retaining physical page numbers."""
    try:
        with pymupdf.open(str(path)) as pdf:
            if not pdf.is_pdf or pdf.is_repaired or pdf.needs_pass:
                raise PDFExtractionError("PDF_INVALID", "请使用完整且未加密的 PDF 文件。")
            if pdf.page_count > max_pages:
                raise PDFExtractionError("PDF_TOO_LARGE", f"文件超过 {max_pages} 页限制。")

            extracted: list[ExtractedPage] = []
            for page_number, page in enumerate(pdf, start=1):
                tables, table_boxes = _extract_tables(page)
                text_blocks: list[str] = []
                try:
                    blocks = page.get_text("blocks", sort=True)
                except TypeError:
                    blocks = page.get_text("blocks")

                for block in blocks:
                    if len(block) < 5:
                        continue
                    block_type = block[6] if len(block) > 6 else 0
                    if block_type != 0:
                        continue
                    if any(_inside_bbox(block, bbox) for bbox in table_boxes):
                        continue
                    value = str(block[4]).strip()
                    if value:
                        text_blocks.append(value)

                page_text = "\n".join(text_blocks).strip()
                extracted.append(
                    ExtractedPage(page=page_number, text=page_text, tables=tuple(tables))
                )
    except PDFExtractionError:
        raise
    except Exception as exc:
        raise PDFExtractionError(
            "PDF_INVALID", "PDF 读取失败，请检查文件是否完整。"
        ) from exc

    if not any(page.content for page in extracted):
        raise PDFExtractionError(
            "PDF_NO_TEXT", "文件没有可提取的文字，请上传带文字层的 PDF。"
        )
    return extracted


def split_page_content(page: ExtractedPage, max_chars: int) -> list[str]:
    """Split unusually long pages without losing their physical page number."""
    content = page.content
    if len(content) <= max_chars:
        return [content]

    pieces: list[str] = []
    remaining = content
    while len(remaining) > max_chars:
        boundary = remaining.rfind("\n", 0, max_chars + 1)
        if boundary < max_chars // 2:
            boundary = max_chars
        piece = remaining[:boundary].strip()
        if piece:
            pieces.append(piece)
        remaining = remaining[boundary:].strip()
    if remaining:
        pieces.append(remaining)
    return pieces
