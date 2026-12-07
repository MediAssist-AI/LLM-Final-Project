"""Run the V2 PDF summarizer against a local PDF and print timing diagnostics.

Run from the repository root:
    python evaluation/test_pdf_summary_v2.py "path/to/document.pdf" --language zh-CN
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env", override=False)

from app.model_client import QwenClient
from document.service_v2 import DocumentSummaryServiceV2
from shared.locales import LANGUAGE_NAMES


def main() -> int:
    parser = argparse.ArgumentParser(description="Test the MediAssist PDF Summary V2 pipeline.")
    parser.add_argument("pdf", type=Path, help="Path to a local PDF file")
    parser.add_argument(
        "--language",
        default="zh-CN",
        choices=list(LANGUAGE_NAMES),
        help="Output language (default: zh-CN)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=3,
        choices=range(1, 5),
        help="Maximum concurrent map requests (default: 3)",
    )
    args = parser.parse_args()

    pdf_path = args.pdf.expanduser().resolve()
    if not pdf_path.is_file():
        print(f"PDF not found: {pdf_path}")
        return 2
    if pdf_path.suffix.lower() != ".pdf":
        print("Please provide a .pdf file.")
        return 2

    client = QwenClient.from_env()
    service = DocumentSummaryServiceV2(client, max_workers=args.workers)

    print("=" * 68)
    print("MediAssist AI - PDF SUMMARY V2")
    print("=" * 68)
    print(f"File: {pdf_path.name}")
    print(f"Model: {client.model or 'NOT CONFIGURED'}")
    print(f"Language: {LANGUAGE_NAMES[args.language]}")
    print(f"Map concurrency: {args.workers}")
    print("\nProcessing PDF...")

    with pdf_path.open("rb") as uploaded:
        result, metrics = service.summarize_document_with_metrics(
            uploaded,
            pdf_path.name,
            response_language=args.language,
        )

    print("\n========== PERFORMANCE ==========")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"Total latency: {result['latency_ms'] / 1000:.2f} seconds")
    print("\n========== MODEL CALL BREAKDOWN ==========")
    print(
        f"Actual calls: {metrics.get('model_calls', 0)} / "
        f"planned: {metrics.get('model_calls_planned', 0)}"
    )
    for call in metrics.get("model_call_details", []):
        error = f" | error={call['error_code']}" if call.get("error_code") else ""
        print(
            f"{call['stage']:<12} {call['status']:<9} "
            f"wall={call['wall_ms']:>8.1f} ms | "
            f"reported={call['reported_latency_ms']:>8.1f} ms | "
            f"prompt={call['prompt_chars']:>7} chars | "
            f"output={call.get('output_chars', 0):>6} chars"
            f"{error}"
        )

    print("\n========== RESULT ==========")
    print(f"Status: {result['status']}")
    if result["status"] == "error":
        print("Error:", json.dumps(result["error"], ensure_ascii=False))
        return 1

    print("\nSUMMARY\n")
    print(result["summary"])
    print("\nKEY POINTS")
    for index, point in enumerate(result["key_points"], start=1):
        pages = ", ".join(str(page) for page in point["pages"])
        print(f"{index}. {point['text']} [PDF page(s): {pages}]")
    print("\nPDF SUMMARY V2: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
