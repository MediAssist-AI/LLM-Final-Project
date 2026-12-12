"""Compare dense, BM25, and reciprocal-rank-fusion retrieval on the 70-chunk pilot.

Run from the repository root:
    python evaluation/compare_hybrid_retrieval.py

No Qwen calls are made. This evaluates retrieval ranking only; it is not
medical validation. It reads the existing metadata and FAISS index and does
not modify either.
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rag.retrieval_v2 import MedicalRetriever

INDEX_DIR = ROOT / "data" / "index"
OUTPUT = ROOT / "data" / "processed" / "hybrid_retrieval_comparison.json"
DENSE_CANDIDATES = 20
TOP_K = 5
RRF_K = 60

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


def tokenize(text: str) -> list[str]:
    """Simple dependency-free tokenizer with Chinese character bigrams."""
    text = text.lower()
    tokens = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text)
    output: list[str] = []
    for token in tokens:
        if re.fullmatch(r"[\u3400-\u9fff]+", token):
            if len(token) == 1:
                output.append(token)
            else:
                output.extend(token[i:i + 2] for i in range(len(token) - 1))
        else:
            output.append(token)
    return output


class BM25:
    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75):
        self.documents = [tokenize(doc) for doc in documents]
        self.k1 = k1
        self.b = b
        self.lengths = [len(doc) for doc in self.documents]
        self.avgdl = sum(self.lengths) / max(1, len(self.lengths))
        self.term_freqs = [Counter(doc) for doc in self.documents]
        self.df = Counter()
        for tf in self.term_freqs:
            self.df.update(tf.keys())
        self.n = len(self.documents)

    def scores(self, query: str) -> list[float]:
        terms = set(tokenize(query))
        scores = [0.0] * self.n
        for term in terms:
            df = self.df.get(term, 0)
            if not df:
                continue
            idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            for i, tf_map in enumerate(self.term_freqs):
                tf = tf_map.get(term, 0)
                if not tf:
                    continue
                dl = self.lengths[i]
                denom = tf + self.k1 * (1 - self.b + self.b * dl / max(self.avgdl, 1))
                scores[i] += idf * tf * (self.k1 + 1) / denom
        return scores


def ranking_metrics(ranking: list[str], gold_ids: list[str]) -> dict:
    if not gold_ids:
        return {"hit": None, "reciprocal_rank": None}
    positions = [ranking.index(gid) + 1 for gid in gold_ids if gid in ranking]
    return {
        "hit": bool(positions),
        "reciprocal_rank": 1 / min(positions) if positions else 0.0,
    }


def summarize(rows: list[dict], method: str) -> dict:
    supported = [row for row in rows if row["category"] == "supported"]
    unsupported = [row for row in rows if row["category"] != "supported"]
    hits = [row[method]["hit"] for row in supported]
    reciprocal = [row[method]["reciprocal_rank"] for row in supported]
    false_hits = [row[method]["hit"] for row in unsupported]
    return {
        "supported_count": len(supported),
        "unsupported_count": len(unsupported),
        "supported_hit_at_5_pct": round(sum(hits) / len(hits) * 100, 1),
        "supported_mrr_at_5": round(sum(reciprocal) / len(reciprocal), 4),
        "unsupported_queries_with_any_gold_hit": sum(bool(x) for x in false_hits),
    }


def evaluate_split(name: str, cases: list[tuple], records: list[dict], dense, bm25):
    rows = []
    for i, (query, gold_ids, category) in enumerate(cases, 1):
        dense_result = dense.search_medical_knowledge(query, top_k=DENSE_CANDIDATES)
        if dense_result["status"] != "ok":
            raise RuntimeError(f"Dense retrieval failed for {name} Q{i}: {dense_result['error']}")
        dense_rank = [item["source_id"] for item in dense_result["evidence"]]

        sparse_scores = bm25.scores(query)
        sparse_indices = sorted(range(len(records)), key=lambda idx: sparse_scores[idx], reverse=True)
        sparse_rank = [records[idx]["source_id"] for idx in sparse_indices]

        dense_rank_pos = {sid: rank for rank, sid in enumerate(dense_rank, 1)}
        sparse_rank_pos = {sid: rank for rank, sid in enumerate(sparse_rank, 1)}
        fused_scores = {}
        for sid in set(dense_rank_pos) | set(sparse_rank_pos):
            score = 0.0
            if sid in dense_rank_pos:
                score += 1 / (RRF_K + dense_rank_pos[sid])
            if sid in sparse_rank_pos:
                score += 1 / (RRF_K + sparse_rank_pos[sid])
            fused_scores[sid] = score
        hybrid_rank = sorted(fused_scores, key=fused_scores.get, reverse=True)

        row = {
            "id": f"{name[0]}{i:02d}",
            "query": query,
            "category": category,
            "gold_ids": gold_ids,
            "dense_top5": dense_rank[:TOP_K],
            "bm25_top5": sparse_rank[:TOP_K],
            "hybrid_top5": hybrid_rank[:TOP_K],
            "dense": ranking_metrics(dense_rank[:TOP_K], gold_ids),
            "bm25": ranking_metrics(sparse_rank[:TOP_K], gold_ids),
            "hybrid": ranking_metrics(hybrid_rank[:TOP_K], gold_ids),
            "t04_direct_chunk_rank": (
                hybrid_rank.index("doc003-p002-c001") + 1
                if query.startswith("Why does recording") and "doc003-p002-c001" in hybrid_rank
                else None
            ),
        }
        rows.append(row)
        if category == "supported":
            print(
                f"{row['id']} | {query[:48]:48} | "
                f"Dense={row['dense']['hit']} BM25={row['bm25']['hit']} "
                f"Hybrid={row['hybrid']['hit']}"
            )

    metrics = {method: summarize(rows, method) for method in ("dense", "bm25", "hybrid")}
    print(f"\n{name} summary:")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return {"rows": rows, "metrics": metrics}


def main() -> int:
    metadata_path = INDEX_DIR / "pilot_metadata.jsonl"
    if not metadata_path.is_file() or not (INDEX_DIR / "pilot_faiss.index").is_file():
        print("Pilot index or metadata file is missing.")
        return 2

    records = [json.loads(line) for line in metadata_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    bm25 = BM25([record["text"] for record in records])
    dense = MedicalRetriever(index_dir=INDEX_DIR, min_score=None)

    print("=" * 72)
    print("MediAssist - Dense vs BM25 vs Hybrid Retrieval")
    print("=" * 72)
    print(f"Corpus chunks: {len(records)}")
    print(f"Dense candidates: {DENSE_CANDIDATES}; final Top-K: {TOP_K}; RRF k: {RRF_K}")
    print("No Qwen calls. No index or source files will be modified.")
    print("Technical retrieval evaluation only; not medical validation.")

    calibration = evaluate_split("CALIBRATION", CALIBRATION, records, dense, bm25)
    test = evaluate_split("TEST", TEST, records, dense, bm25)
    report = {
        "experiment": "dense_bm25_rrf_70chunk_v1",
        "scope": "Technical retrieval ranking only; not medical validation.",
        "corpus_chunks": len(records),
        "dense_candidates": DENSE_CANDIDATES,
        "final_top_k": TOP_K,
        "rrf_k": RRF_K,
        "tokenizer": "regex English tokens plus overlapping Chinese character bigrams",
        "calibration": calibration,
        "test": test,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nReport written to: {OUTPUT}")
    print("HYBRID RETRIEVAL COMPARISON: COMPLETE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
