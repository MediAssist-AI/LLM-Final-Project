"""MediAssist AI: pilot dense retrieval, not a medical answer service.
Run from the project root: python rag/retrieval.py
The public result fields follow INTERFACE_SPEC.md v1.0.
A configured min_score is a query-level gate; accepted queries retain full Top-K.
"""
from pathlib import Path
from time import perf_counter
from threading import Lock
import json
import math

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL_NAME = "BAAI/bge-m3"
DIMENSION = 1024
MAX_LENGTH = 512

# Streamlit creates one RAG service per browser session. Share the heavyweight
# embedding model within the Python process instead of loading a copy per user.
_MODEL_LOCK = Lock()
_ENCODE_LOCK = Lock()
_SHARED_EMBEDDING_MODEL = None


def _get_shared_embedding_model():
    global _SHARED_EMBEDDING_MODEL
    if _SHARED_EMBEDDING_MODEL is None:
        with _MODEL_LOCK:
            if _SHARED_EMBEDDING_MODEL is None:
                from FlagEmbedding import BGEM3FlagModel
                _SHARED_EMBEDDING_MODEL = BGEM3FlagModel(
                    MODEL_NAME, use_fp16=False, devices=["cpu"]
                )
    return _SHARED_EMBEDDING_MODEL


class IndexUnavailableError(RuntimeError):
    """Missing or invalid index/metadata pair."""


def evidence_from_record(record, score=None):
    return {
        "source_id": record["source_id"],
        "document_id": record["document_id"],
        "document_title": record["document_title"],
        "source_organization": record.get("source_organization"),
        "source_url": record.get("source_url"),
        "page": record["page"],
        "section_title": record.get("section_title"),
        "text": record["text"],
        "score": score,
    }


class MedicalRetriever:
    def __init__(self, index_dir=ROOT / "data" / "index", min_score=None):
        if min_score is not None and (not math.isfinite(min_score) or not -1 <= min_score <= 1):
            raise ValueError("min_score must be None or a finite number in [-1, 1]")
        self.index_dir = Path(index_dir)
        # None is intentionally uncalibrated: diagnostic candidate retrieval only.
        # A numeric min_score gates the whole query using its best Top-K score;
        # it does not remove individual chunks from an accepted query.
        self.min_score = min_score
        self._index = None
        self._records = None
        self._by_id = None
        self._model = None
        self._index_lock = Lock()

    def _load_index(self):
        if self._index is not None:
            return
        with self._index_lock:
            if self._index is not None:
                return
            self._load_index_locked()

    def _load_index_locked(self):
        try:
            import faiss
            with (self.index_dir / "pilot_metadata.jsonl").open(encoding="utf-8") as f:
                records = [json.loads(line) for line in f if line.strip()]
            index = faiss.read_index(str(self.index_dir / "pilot_faiss.index"))
            if index.d != DIMENSION or index.ntotal != len(records) or not records:
                raise ValueError("Index dimensions or record count mismatch")
            if index.metric_type != faiss.METRIC_INNER_PRODUCT:
                raise ValueError("Expected inner product index")
            by_id = {}
            for row in records:
                evidence = evidence_from_record(row)
                if any(not isinstance(evidence[k], str) or not evidence[k].strip()
                       for k in ("source_id", "document_id", "document_title", "text")):
                    raise ValueError("Invalid evidence metadata")
                if type(evidence["page"]) is not int or evidence["page"] < 1:
                    raise ValueError("Invalid physical page number")
                if row.get("quality_decision") != "pilot":
                    raise ValueError("Non-pilot record in pilot index")
                sid = evidence["source_id"]
                if sid in by_id:
                    raise ValueError("Duplicate source ID")
                by_id[sid] = row
            self._records, self._by_id, self._index = records, by_id, index
        except Exception as exc:
            raise IndexUnavailableError("Pilot knowledge index is unavailable or invalid.") from exc

    def warmup(self):
        """Load this session's small FAISS index and the process-wide encoder."""
        self._load_index()
        self._model = _get_shared_embedding_model()

    def _encode_query(self, query):
        if self._model is None:
            self._model = _get_shared_embedding_model()
        # The shared CPU encoder is protected because sessions may query together.
        with _ENCODE_LOCK:
            result = self._model.encode(
                [query], batch_size=1, max_length=MAX_LENGTH,
                return_dense=True, return_sparse=False, return_colbert_vecs=False,
            )
        vec = np.asarray(result["dense_vecs"], dtype=np.float32)
        if vec.shape != (1, DIMENSION) or not np.isfinite(vec).all():
            raise ValueError("Invalid query embedding")
        norm = float(np.linalg.norm(vec))
        if not math.isfinite(norm) or norm < 1e-12:
            raise ValueError("Invalid query norm")
        return np.ascontiguousarray(vec / norm, dtype=np.float32)

    def search_medical_knowledge(self, query: str, top_k: int = 5) -> dict:
        start = perf_counter()
        q = query.strip() if isinstance(query, str) else ""

        def finish(status, evidence=None, code=None, message=None, retryable=False):
            return {
                "status": status, "query": q, "evidence": evidence or [],
                "latency_ms": (perf_counter() - start) * 1000,
                "error": None if code is None else {
                    "code": code, "message": message, "retryable": retryable,
                },
            }

        if not q or type(top_k) is not int or not 1 <= top_k <= 20:
            return finish("error", code="INVALID_INPUT", message="Enter a non-empty query and top_k from 1 to 20.")
        try:
            self._load_index()
        except IndexUnavailableError:
            return finish("error", code="INDEX_UNAVAILABLE", message="Pilot knowledge index is not ready.")
        try:
            vector = self._encode_query(q)
        except Exception:
            return finish("error", code="MODEL_UNAVAILABLE", message="Embedding model could not encode the query.")
        try:
            scores, ids = self._index.search(vector, min(top_k, self._index.ntotal))
            evidence = []
            for raw_score, raw_id in zip(scores[0], ids[0]):
                idx, score = int(raw_id), float(raw_score)
                if idx == -1:
                    continue
                if not 0 <= idx < len(self._records) or not math.isfinite(score):
                    raise ValueError("Invalid search result")
                evidence.append(evidence_from_record(self._records[idx], score))

            evidence.sort(key=lambda row: row["score"], reverse=True)

            if not evidence:
                return finish("insufficient_evidence")

            # min_score is a query-level acceptance gate based on the best match.
            # If the query passes, retain the complete ranked Top-K candidate set.
            # This matches the calibration protocol used by the 70-chunk evaluation.
            if self.min_score is not None and evidence[0]["score"] < self.min_score:
                return finish("insufficient_evidence")

            return finish("ok", evidence)
        except Exception:
            return finish("error", code="INTERNAL_ERROR", message="Vector search failed.")

    def get_source_evidence(self, source_id: str):
        self._load_index()  # A broken index is not the same as an unknown ID.
        record = self._by_id.get(source_id)
        return evidence_from_record(record) if record is not None else None


def main():
    retriever = MedicalRetriever()
    print("MediAssist AI - Pilot Medical Retrieval")
    print("Diagnostic candidates only; no calibrated threshold or medical approval.")
    print("Enter a public example question, or type exit to stop.")
    while True:
        try:
            query = input("\nQuery: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if query.lower() == "exit":
            break
        if not query:
            continue
        result = retriever.search_medical_knowledge(query, top_k=3)
        print("Status:", result["status"])
        print(f"Latency: {result['latency_ms']:.1f} ms")
        if result["error"]:
            print(json.dumps(result["error"], ensure_ascii=False))
            continue
        for rank, item in enumerate(result["evidence"], 1):
            print(f"\nRank {rank} | Score: {item['score']:.4f}")
            print("Source ID:", item["source_id"])
            print("Document:", item["document_title"])
            print("Organization:", item["source_organization"])
            print("PDF page:", item["page"])
            print("Source URL:", item["source_url"])
            print("Text:", item["text"][:350].replace("\n", " "))
    print("Retrieval test ended.")


if __name__ == "__main__":
    main()
