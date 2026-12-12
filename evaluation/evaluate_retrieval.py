"""Run technical retrieval evaluation against the local pilot FAISS index.

Run from the repository root:
    python -m evaluation.evaluate_retrieval --index-dir data/index
This evaluates retrieval only. It does not call Qwen or judge generated answers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from evaluation.retrieval_metrics import evaluate_case, summarize_results


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "evaluation" / "retrieval_test_cases.json"


def load_dataset(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise ValueError("Dataset must be a JSON object containing a cases list.")
    if not payload["cases"]:
        raise ValueError("Dataset contains no test cases.")

    seen = set()
    for case in payload["cases"]:
        if not isinstance(case, dict):
            raise ValueError("Every test case must be an object.")
        case_id = case.get("id")
        query = case.get("query")
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise ValueError("Every test case needs a unique, non-empty id.")
        if not isinstance(query, str) or not query.strip():
            raise ValueError(f"Test case {case_id} has an empty query.")
        seen.add(case_id)
        # Reuse the metric validator before any expensive model is loaded.
        evaluate_case(case, {"status": "insufficient_evidence", "evidence": []}, 1)
    return payload


def validate_relevant_ids(cases: list[dict], index_dir: Path) -> None:
    metadata_path = index_dir / "pilot_metadata.jsonl"
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Metadata file not found: {metadata_path}")
    source_ids = set()
    review_statuses = set()
    with metadata_path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid metadata JSON on line {line_number}.") from exc
            source_id = record.get("source_id")
            if isinstance(source_id, str):
                source_ids.add(source_id)
            status = record.get("review_status")
            if isinstance(status, str):
                review_statuses.add(status)

    missing = sorted({
        source_id
        for case in cases
        for source_id in case["relevant_source_ids"]
        if source_id not in source_ids
    })
    if missing:
        raise ValueError(
            "The evaluation set references source IDs missing from this index: "
            + ", ".join(missing)
        )
    if len(review_statuses) > 1 or (review_statuses and review_statuses != {"pending"}):
        print(
            "Warning: the corpus review_status values are not uniformly pending; "
            "inspect the metadata before interpreting the benchmark.",
            file=sys.stderr,
        )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate MediAssist's BGE-M3/FAISS pilot retrieval quality."
    )
    parser.add_argument("--index-dir", type=Path, default=Path(os.getenv("INDEX_DIR", "data/index")))
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--min-score", type=float, default=None,
        help="Override RAG_MIN_SCORE for this run."
    )
    parser.add_argument(
        "--no-threshold", action="store_true",
        help="Diagnostic ranking only; do not calculate abstention rates."
    )
    parser.add_argument(
        "--output", type=Path, default=None,
        help="Optional path for a JSON report. Without this flag, only the console summary is printed."
    )
    args = parser.parse_args()
    if args.top_k < 1 or args.top_k > 20:
        parser.error("--top-k must be between 1 and 20.")
    if args.no_threshold and args.min_score is not None:
        parser.error("Use either --no-threshold or --min-score, not both.")
    return args


def main() -> int:
    args = parse_args()
    try:
        dataset = load_dataset(args.cases)
        validate_relevant_ids(dataset["cases"], args.index_dir)

        # Import lazily so dataset validation and help output do not require RAG packages.
        from rag.retrieval_v2 import MedicalRetriever
        from rag.service_v2_final import DEFAULT_MIN_SCORE

        configured = os.getenv("RAG_MIN_SCORE", "").strip()
        if args.no_threshold:
            min_score = None
        elif args.min_score is not None:
            min_score = args.min_score
        elif configured:
            min_score = float(configured)
        else:
            min_score = DEFAULT_MIN_SCORE

        retriever = MedicalRetriever(index_dir=args.index_dir, min_score=min_score)

        # Load FAISS and BGE-M3 once before timing the benchmark queries.
        # The warm-up is reported separately and is not included in latency metrics.
        warmup_case = dataset["cases"][0]
        warmup_result = retriever.search_medical_knowledge(warmup_case["query"], top_k=1)
        if warmup_result["status"] == "error":
            code = (warmup_result.get("error") or {}).get("code", "UNKNOWN")
            raise RuntimeError(f"Retrieval warm-up failed ({code}).")
        warmup_latency_ms = warmup_result.get("latency_ms")

        rows = []
        for case in dataset["cases"]:
            result = retriever.search_medical_knowledge(case["query"], top_k=args.top_k)
            rows.append(evaluate_case(case, result, args.top_k))

        summary = summarize_results(
            rows, args.top_k, threshold_enabled=min_score is not None
        )
        report = {
            "dataset_name": dataset.get("dataset_name"),
            "dataset_version": dataset.get("dataset_version"),
            "evaluation_scope": dataset.get("evaluation_scope", "technical_retrieval_only"),
            "corpus_review_status": dataset.get("corpus_review_status", "unknown"),
            "ground_truth_status": dataset.get("ground_truth_status", "unknown"),
            "run_config": {
                "index_dir": str(args.index_dir),
                "top_k": args.top_k,
                "min_score": min_score,
                "threshold_mode": "disabled_diagnostic" if min_score is None else "enabled",
                "model": "BAAI/bge-m3",
                "vector_store": "FAISS",
                "qwen_calls": 0,
                "warmup_query_id": warmup_case["id"],
                "warmup_latency_ms": warmup_latency_ms,
                "measured_latency_excludes_warmup": True,
                "index_sha256": {
                    "pilot_metadata.jsonl": sha256_file(args.index_dir / "pilot_metadata.jsonl"),
                    "pilot_faiss.index": sha256_file(args.index_dir / "pilot_faiss.index"),
                },
            },
            "summary": summary,
            "cases": rows,
        }

        print("MediAssist AI — technical retrieval evaluation")
        print(f"Dataset: {report['dataset_name']} v{report['dataset_version']}")
        print(
            f"Cases: {summary['case_count']} "
            f"(answerable={summary['answerable_case_count']}, "
            f"unanswerable={summary['unanswerable_case_count']})"
        )
        print(
            "Mode: "
            + ("diagnostic (threshold disabled)" if min_score is None else f"threshold enabled ({min_score:.6f})")
        )
        print(f"Recall@{args.top_k}: {summary[f'recall_at_{args.top_k}']}")
        print(f"Hit Rate@{args.top_k}: {summary[f'hit_rate_at_{args.top_k}']}")
        print(f"MRR@{args.top_k}: {summary[f'mrr_at_{args.top_k}']}")
        print(f"Answerable acceptance rate: {summary['answerable_acceptance_rate']}")
        print(f"Unanswerable correct abstention rate: {summary['unanswerable_correct_abstention_rate']}")
        print(f"Unanswerable false-accept rate: {summary['unanswerable_false_accept_rate']}")
        print(f"Mean retrieval latency: {summary['latency_ms']['mean']} ms")
        print(f"Retrieval errors: {summary['error_count']}")
        print("\nPer-case results:")
        for row in rows:
            if row["expected_answerable"]:
                detail = (
                    f"Recall={row['recall_at_k']:.2f}, "
                    f"Hit={int(row['hit_at_k'])}, MRR={row['reciprocal_rank_at_k']:.2f}"
                )
            else:
                detail = (
                    f"CorrectAbstention={row['correct_abstention']}, "
                    f"FalseAccept={row['false_accept']}"
                )
            print(f"- {row['id']}: status={row['status']}; {detail}; {row['latency_ms']} ms")

        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"\nJSON report written to: {args.output}")
        print(
            "\nReminder: this is technical retrieval evaluation only. "
            "The pilot source review status is pending."
        )
        return 1 if summary["error_count"] else 0
    except (OSError, ValueError, ImportError, RuntimeError) as exc:
        print(f"Evaluation could not start: {exc}", file=sys.stderr)
        print(
            "Check the index files and install the same FAISS, NumPy, and FlagEmbedding "
            "dependencies used by rag-core.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
