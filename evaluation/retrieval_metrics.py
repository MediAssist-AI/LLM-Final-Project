"""Pure-Python metrics for the MediAssist retrieval evaluation harness."""

from __future__ import annotations

import math
from statistics import mean, median


def evaluate_case(case: dict, retrieval_result: dict, top_k: int) -> dict:
    """Score one retrieval result against provisional relevant source IDs."""
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k must be a positive integer")

    expected_answerable = case.get("expected_answerable")
    relevant_ids = case.get("relevant_source_ids", [])
    if type(expected_answerable) is not bool or not isinstance(relevant_ids, list):
        raise ValueError("Each case needs expected_answerable and relevant_source_ids")
    if expected_answerable and not relevant_ids:
        raise ValueError("Answerable cases must define at least one relevant source ID")
    if not expected_answerable and relevant_ids:
        raise ValueError("Unanswerable cases must not define relevant source IDs")

    evidence = retrieval_result.get("evidence", [])
    if not isinstance(evidence, list):
        evidence = []
    evidence = evidence[:top_k]
    ranked_ids = [
        item.get("source_id")
        for item in evidence
        if isinstance(item, dict) and isinstance(item.get("source_id"), str)
    ]
    status = retrieval_result.get("status", "error")
    latency = retrieval_result.get("latency_ms")
    if isinstance(latency, bool) or not isinstance(latency, (int, float)) or not math.isfinite(latency):
        latency = None

    row = {
        "id": case["id"],
        "topic": case.get("topic"),
        "query": case["query"],
        "expected_answerable": expected_answerable,
        "relevant_source_ids": list(relevant_ids),
        "status": status,
        "ranked_source_ids": ranked_ids,
        "ranked_scores": [
            item.get("score") for item in evidence if isinstance(item, dict)
        ],
        "latency_ms": latency,
        "error_code": (
            retrieval_result.get("error", {}).get("code")
            if isinstance(retrieval_result.get("error"), dict)
            else None
        ),
    }

    if expected_answerable:
        relevant = set(relevant_ids)
        retrieved = set(ranked_ids)
        reciprocal_rank = 0.0
        for rank, source_id in enumerate(ranked_ids, start=1):
            if source_id in relevant:
                reciprocal_rank = 1.0 / rank
                break
        row.update({
            "recall_at_k": len(relevant & retrieved) / len(relevant),
            "hit_at_k": bool(relevant & retrieved),
            "reciprocal_rank_at_k": reciprocal_rank,
            "answerable_accepted": status == "ok",
            "correct_abstention": None,
            "false_accept": None,
        })
    else:
        row.update({
            "recall_at_k": None,
            "hit_at_k": None,
            "reciprocal_rank_at_k": None,
            "answerable_accepted": None,
            "correct_abstention": status == "insufficient_evidence",
            "false_accept": status == "ok",
        })
    return row


def _rate(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(percentile / 100 * len(ordered)) - 1)
    return round(ordered[index], 2)


def summarize_results(rows: list[dict], top_k: int, threshold_enabled: bool = True) -> dict:
    """Produce macro retrieval metrics and threshold/latency diagnostics."""
    answerable = [row for row in rows if row["expected_answerable"]]
    unanswerable = [row for row in rows if not row["expected_answerable"]]
    latencies = [
        row["latency_ms"] for row in rows
        if isinstance(row.get("latency_ms"), (int, float))
        and not isinstance(row.get("latency_ms"), bool)
        and math.isfinite(row["latency_ms"])
    ]

    def macro(key: str) -> float | None:
        values = [row[key] for row in answerable if row.get(key) is not None]
        return round(mean(values), 4) if values else None

    return {
        "case_count": len(rows),
        "answerable_case_count": len(answerable),
        "unanswerable_case_count": len(unanswerable),
        f"recall_at_{top_k}": macro("recall_at_k"),
        f"hit_rate_at_{top_k}": macro("hit_at_k"),
        f"mrr_at_{top_k}": macro("reciprocal_rank_at_k"),
        "answerable_acceptance_rate": _rate([
            row["answerable_accepted"] for row in answerable
        ]),
        "unanswerable_correct_abstention_rate": (
            _rate([row["correct_abstention"] for row in unanswerable])
            if threshold_enabled else None
        ),
        "unanswerable_false_accept_rate": (
            _rate([row["false_accept"] for row in unanswerable])
            if threshold_enabled else None
        ),
        "error_count": sum(row["status"] == "error" for row in rows),
        "latency_ms": {
            "mean": round(mean(latencies), 2) if latencies else None,
            "median": round(median(latencies), 2) if latencies else None,
            "p95": _percentile(latencies, 95),
        },
    }
