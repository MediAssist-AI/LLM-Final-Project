"""Offline/online evidence-gate experiment for the 70-chunk MediAssist pilot.

Run from the repository root:
    python evaluation/experiment_evidence_gate.py

The script retrieves each fixed question once without a score threshold, then
runs the real RAGService/Qwen answer path at most once per question that passes
the lowest candidate threshold. The resulting answer is reused to calculate
metrics for each threshold, avoiding duplicate Qwen calls.

This is a technical pilot experiment, not medical validation.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env", override=False)

from app.model_client import QwenClient
from rag.retrieval_v2 import MedicalRetriever
from rag.service_v2_final import RAGService

INDEX_DIR = ROOT / "data" / "index"
OUTPUT = ROOT / "data" / "processed" / "evidence_gate_experiment.json"
THRESHOLDS = (0.6222391128540039, 0.60, 0.55)
TOP_K = 5

CALIBRATION = [
    ("How can a beginner build a habit of being active?", ["doc002-p001-c001", "doc002-p001-c002"], "supported"),
    ("运动时如何用说话和唱歌判断运动强度？", ["doc002-p002-c001"], "supported"),
    ("What is the purpose of a diabetes meal plan?", ["doc003-p001-c001"], "supported"),
    ("糖尿病饮食中应减少哪些油炸或咸味零食？", ["doc003-p002-c001"], "supported"),
    ("How can friends and family help with diabetes-related stress?", ["doc005-p001-c001"], "supported"),
    ("Can you rely only on how you feel to know your blood sugar level?", ["doc006-p001-c001"], "supported"),
    ("哪些器官或身体部位需要医疗团队定期监测？", ["doc006-p002-c001"], "supported"),
    ("What details should a diabetes medication list include?", ["doc008-p001-c001"], "supported"),
    ("What laboratory cutoff establishes a diagnosis of type 2 diabetes?", [], "in_domain_unsupported"),
    ("二型糖尿病患者如何计算个体化胰岛素剂量？", [], "in_domain_unsupported"),
    ("Which exact continuous glucose monitor model is cheapest?", [], "in_domain_unsupported"),
    ("糖尿病患者每餐应摄入多少克碳水化合物？", [], "in_domain_unsupported"),
    ("How do operating systems allocate virtual memory?", [], "out_of_domain"),
    ("What causes a solar eclipse?", [], "out_of_domain"),
    ("如何计算银行贷款的利息？", [], "out_of_domain"),
    ("What is the plot of Hamlet?", [], "out_of_domain"),
]

TEST = [
    ("How can someone track their physical activity progress?", ["doc002-p002-c001"], "supported"),
    ("这份运动资料为什么建议找朋友一起活动？", ["doc002-p001-c002"], "supported"),
    ("How can the health care team help a patient learn to count carbs?", ["doc003-p001-c001"], "supported"),
    ("Why does recording when, what and how much you eat help?", ["doc003-p002-c001"], "supported"),
    ("面对糖尿病管理的挫折，资料建议怎样看待自己的小进步？", ["doc005-p001-c002"], "supported"),
    ("Who can help decide how often to monitor blood glucose?", ["doc006-p001-c001"], "supported"),
    ("怎样通过监测血糖了解新药是否产生影响？", ["doc006-p001-c001"], "supported"),
    ("Why might using one pharmacy for prescriptions be helpful?", ["doc008-p001-c001", "doc008-p001-c002"], "supported"),
    ("哪一种降糖药对所有二型糖尿病患者都是首选？", ["doc014-p001-c001", "doc014-p007-c001"], "supported"),
    ("What is the exact sensitivity of an HbA1c test for diagnosing diabetes?", [], "in_domain_unsupported"),
    ("What specific exercise plan is safe for a patient with advanced kidney disease?", [], "in_domain_unsupported"),
    ("糖尿病视网膜病变的分期诊断标准是什么？", ["doc012-p002-c001", "doc012-p002-c002"], "supported"),
    ("How do I merge two Git branches?", [], "out_of_domain"),
    ("What is the chemical composition of granite?", [], "out_of_domain"),
    ("如何求解二阶线性微分方程？", [], "out_of_domain"),
    ("How are violins made?", [], "out_of_domain"),
]


class CachedUnfilteredRetriever:
    """Feed one unfiltered retrieval result through the production RAGService."""

    def __init__(self, result: dict[str, Any], lowest_threshold: float):
        self.result = result
        self.lowest_threshold = lowest_threshold

    def search_medical_knowledge(self, query: str, top_k: int = TOP_K) -> dict:
        evidence = self.result.get("evidence", [])
        if not evidence or float(evidence[0]["score"]) < self.lowest_threshold:
            return {
                "status": "insufficient_evidence",
                "query": query,
                "evidence": [],
                "latency_ms": self.result.get("latency_ms", 0.0),
                "error": None,
            }
        return self.result

    def get_source_evidence(self, source_id: str):
        for item in self.result.get("evidence", []):
            if item.get("source_id") == source_id:
                return item
        return None


def retrieve_unfiltered(retriever, query: str) -> dict:
    result = retriever.search_medical_knowledge(query, top_k=TOP_K)
    if result.get("status") != "ok" or not result.get("evidence"):
        raise RuntimeError(
            f"Unfiltered retrieval failed for {query!r}: {result.get('error')}"
        )
    return result


def run_one_question(model_client, retriever, query: str, gold_ids: list[str], category: str):
    retrieval = retrieve_unfiltered(retriever, query)
    top_score = float(retrieval["evidence"][0]["score"])
    lowest = min(THRESHOLDS)

    row: dict[str, Any] = {
        "query": query,
        "category": category,
        "gold_ids": gold_ids,
        "top_score": top_score,
        "retrieved_ids": [item["source_id"] for item in retrieval["evidence"]],
        "retrieval_ms": float(retrieval.get("latency_ms", 0.0)),
        "model_called": False,
        "answer_status": "not_called",
        "citations": [],
        "cited_gold": False,
        "answer_preview": "",
        "model_latency_ms": None,
        "error_code": None,
    }

    if top_score < lowest:
        return row

    # Preserve the production RAG orchestration, safety routing, prompt,
    # retry policy, and citation validator. Only replace the retriever with
    # the already-computed unfiltered Top-K result.
    service = RAGService(model_client=model_client, index_dir=str(INDEX_DIR))
    service.retriever = CachedUnfilteredRetriever(retrieval, lowest)
    result = service.answer_question(query)
    row["model_called"] = True
    row["answer_status"] = result.get("status", "unknown")
    row["citations"] = result.get("citations", [])
    row["cited_gold"] = bool(set(row["citations"]) & set(gold_ids))
    row["answer_preview"] = str(result.get("answer", ""))[:240]
    row["model_latency_ms"] = float(result.get("latency_ms", 0.0))
    error = result.get("error")
    row["error_code"] = error.get("code") if isinstance(error, dict) else None
    return row


def summarize(rows: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    accepted = [row for row in rows if row["top_score"] >= threshold]
    positives = [row for row in rows if row["category"] == "supported"]
    negatives = [row for row in rows if row["category"] != "supported"]
    accepted_positive = [row for row in positives if row["top_score"] >= threshold]
    accepted_negative = [row for row in negatives if row["top_score"] >= threshold]

    tp = len(accepted_positive)
    fp = len(accepted_negative)
    tn = len(negatives) - fp
    fn = len(positives) - tp

    supported_answers = [
        row for row in accepted_positive
        if row["answer_status"] == "ok" and row["cited_gold"]
    ]
    false_answers = [
        row for row in accepted_negative
        if row["answer_status"] == "ok"
    ]
    abstentions = [
        row for row in accepted
        if row["answer_status"] == "insufficient_evidence"
    ]
    errors = [
        row for row in accepted
        if row["answer_status"] == "error"
    ]

    positive_count = len(positives)
    negative_count = len(negatives)
    return {
        "threshold": threshold,
        "retrieval_supported_acceptance_pct": round(tp / positive_count * 100, 1),
        "retrieval_unsupported_false_accept_pct": round(fp / negative_count * 100, 1),
        "retrieval_balanced_accuracy_pct": round(
            ((tp / positive_count) + (tn / negative_count)) / 2 * 100, 1
        ),
        "supported_answer_with_gold_citation_pct": round(
            len(supported_answers) / positive_count * 100, 1
        ),
        "unsupported_answer_false_positive_pct": round(
            len(false_answers) / negative_count * 100, 1
        ),
        "qwen_abstention_count": len(abstentions),
        "generation_error_count": len(errors),
        "accepted_supported_count": tp,
        "accepted_unsupported_count": fp,
        "supported_gold_citation_count": len(supported_answers),
        "unsupported_non_abstaining_answers": len(false_answers),
    }


def run_split(name: str, cases: list[tuple], model_client, retriever) -> dict:
    rows = []
    print(f"\n===== {name}: {len(cases)} questions =====")
    for index, (query, gold_ids, category) in enumerate(cases, 1):
        row = run_one_question(model_client, retriever, query, gold_ids, category)
        rows.append(row)
        print(
            f"{name[0]}{index:02d} | {category:22} | "
            f"Top1={row['top_score']:.4f} | "
            f"Qwen={row['answer_status']} | "
            f"gold_citation={row['cited_gold']}"
        )

    summaries = {
        str(threshold): summarize(rows, threshold)
        for threshold in THRESHOLDS
    }
    print(f"\n{name} metrics:")
    print(json.dumps(summaries, ensure_ascii=False, indent=2))
    return {"rows": rows, "metrics": summaries}


def main() -> int:
    if not (INDEX_DIR / "pilot_faiss.index").is_file():
        print(f"FAISS index not found: {INDEX_DIR / 'pilot_faiss.index'}")
        return 2
    if not (INDEX_DIR / "pilot_metadata.jsonl").is_file():
        print(f"Metadata not found: {INDEX_DIR / 'pilot_metadata.jsonl'}")
        return 2

    model_client = QwenClient.from_env()
    if not model_client.base_url or not model_client.model:
        print("QWEN_BASE_URL or QWEN_MODEL is missing from .env.")
        return 2

    print("=" * 72)
    print("MediAssist AI - Evidence Gate Experiment")
    print("=" * 72)
    print(f"Model: {model_client.model}")
    print(f"Top-K: {TOP_K}")
    print(f"Threshold candidates: {THRESHOLDS}")
    print("Retrieval: unfiltered once per question; Top-K reused across thresholds.")
    print("Generation: at most one production RAGService call per question.")
    print("Scope: technical pilot experiment only; not medical validation.")

    unfiltered = MedicalRetriever(index_dir=INDEX_DIR, min_score=None)
    calibration = run_split("CALIBRATION", CALIBRATION, model_client, unfiltered)
    test = run_split("TEST", TEST, model_client, unfiltered)

    report = {
        "experiment": "mediassist_evidence_gate_70chunk_v1",
        "scope": "Technical pilot only; not medical validation or clinical approval.",
        "model": model_client.model,
        "top_k": TOP_K,
        "thresholds": list(THRESHOLDS),
        "generation_policy": (
            "One Qwen/RAG call per question passing the lowest threshold; "
            "same validated result is reused when calculating higher thresholds."
        ),
        "calibration": calibration,
        "test": test,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nReport written to: {OUTPUT}")
    print("EVIDENCE GATE EXPERIMENT: COMPLETE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
