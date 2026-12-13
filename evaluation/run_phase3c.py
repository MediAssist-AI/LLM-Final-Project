"""MediAssist Phase 3C. Offline by default. Use --run once for four Qwen cases.

Read the frozen Phase 3B rankings verbatim. RAGService alone decides whether
to retry. Keep the complete model responses separate from service responses.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from time import perf_counter
from unittest.mock import patch
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import model_client as qwen
from rag import service_v2_final as rag
from rag.prompts_v2_final import build_messages


OUTPUT = ROOT / "data/processed/phase3c"
RANKINGS = "data/processed/retrieval_depth_comparison.json"
METADATA = "data/index/pilot_metadata.jsonl"
# Hash the reviewed inputs after universal newline decoding (also works with CRLF).
FROZEN = {
    RANKINGS: "a1fa7d0a0f9dba3cbe669fe05253a518d38d9ec6f2aa343cd2356bec361a1cec",
    METADATA: "36191436a7e59178d0fd2703da5b71f69303e8414224cabdd2af1d89a66e76ad",
    "rag/prompts_v2_final.py": "23afe5107f8e7688d0a93b10dbdf9b820ddc6b779f24e3a8af916e63afa8c9fc",
    "rag/service_v2_final.py": "3a4ae8cc8e84c05141001bd248935c5e9321c802a84460c13d655a3cad2a49b5",
    "app/model_client.py": "0e3e86aa1fd56a91b0012a560d3be2d82b9a9fe2d1d55a8a62002ce3f4b7895b",
}
CASES = (
    ("T04-Dense", "T04", "dense_top5"),
    ("T04-RRF", "T04", "hybrid_top5"),
    ("T09-Dense", "T09", "dense_top5"),
    ("T12-Dense", "T12", "dense_top5"),
)
PARAMS = {"temperature": 0.1, "max_tokens": 1024, "timeout_s": 60.0}


def load_cases():
    inputs = {}
    for name, expected in FROZEN.items():
        try:
            content = (ROOT / name).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            raise ValueError(f"Cannot read Phase 3B input: {name}") from None
        if sha256(content.encode("utf-8")).hexdigest() != expected:
            raise ValueError(f"Phase 3B fingerprint mismatch: {name}")
        inputs[name] = content

    rows = {r["id"]: r for r in json.loads(inputs[RANKINGS])["test"]["rows"]}
    records = {r["source_id"]: r for r in map(json.loads, inputs[METADATA].splitlines())}
    cases = []
    for label, qid, column in CASES:
        row = rows[qid]
        ids = row[column]
        query = row["query"]
        if len(ids) != 5 or len(set(ids)) != 5 or rag.URGENT.search(query) or rag.OUT_OF_SCOPE.search(query):
            raise ValueError(f"Unexpected candidate set or routing for {label}")
        # Use the exact evidence fields sent to Qwen. Never sort, score or run FAISS.
        messages = build_messages(query, [records[sid] for sid in ids])
        evidence = json.loads(messages[1]["content"])["evidence"]
        cases.append({"case_id": label, "question_id": qid, "ranking": column,
                      "question": query, "source_ids": ids, "evidence": evidence, "attempts": []})
    return cases


class FrozenRetriever:
    def __init__(self, case):
        self.case = case

    def search_medical_knowledge(self, query, top_k=5):
        if query != self.case["question"] or top_k != 5:
            raise ValueError("Unexpected request")
        return {"status": "ok", "query": query, "evidence": self.case["evidence"],
                "latency_ms": 0.0, "error": None}


def clean(text, client):
    """Do not export credentials, endpoint, headers or provider error bodies."""
    if not isinstance(text, str):
        return None
    for private in (client.api_key, client.base_url):
        if private:
            text = text.replace(private, "[REDACTED]")
    return re.sub(r"(?i)\b(?:Bearer\s+\S+|sk-[A-Za-z0-9_-]{12,})", "[REDACTED]", text)


def inline_ids(text):
    return [m[1:-1] for m in re.findall(rag._CITATION, text)]


def inspect_attempt(result, case, client):
    if result["status"] != "ok":
        return {"validation": "not_run", "error_code": result["error"]["code"]}
    raw = result["text"]
    info = {"raw_model_text": clean(raw, client), "validation": "failed"}
    # Reuse the exact Phase 3B parser for logging only. Never retry in this wrapper.
    try:
        answer, citations, abstained = rag._parse_output(raw, case["evidence"])
    except (ValueError, TypeError) as exc:
        info["validation_error"] = ("invalid_json" if isinstance(exc, json.JSONDecodeError)
                                    else clean(str(exc), client))
        # Preserve observable fields even when a well-formed JSON object failed validation.
        try:
            obj = json.loads(raw)
        except ValueError:
            return info
        if not isinstance(obj, dict):
            return info
        answer, citations = obj.get("answer"), obj.get("citations")
    else:
        info.update(validation="passed", insufficient_evidence=abstained)
    if isinstance(answer, str):
        info["answer"] = clean(answer, client)
        info["inline_citations"] = inline_ids(info["answer"])
    if isinstance(citations, list) and all(isinstance(c, str) for c in citations):
        info["citations"] = [clean(c, client) for c in citations]
    return info


class Recorder:
    def __init__(self, client, case, save):
        self.client, self.case, self.save = client, case, save
        self.expected = build_messages(case["question"], case["evidence"])

    def generate(self, messages, config=None):
        attempts = self.case["attempts"]
        if (len(attempts) >= 2 or (attempts and attempts[0]["validation"] != "failed")
                or config != PARAMS or messages[1:] != self.expected[1:]
                or (not attempts and messages != self.expected)):
            raise RuntimeError("Unexpected invocation blocked")
        entry = {"attempt": len(attempts) + 1, "request_started": False,
                 "response_model": None, "validation": "pending", "model_latency_ms": 0.0}
        attempts.append(entry)
        # A hard stop after this snapshot leaves a pending attempt. Never replay it.
        self.save()
        transport = qwen.urlopen

        @contextmanager
        def observe(request, timeout):
            # The existing client falls back to the requested ID if the response
            # omits "model". Capture the provider's field from the same HTTP body.
            if entry["request_started"]:
                raise RuntimeError("Duplicate HTTP request blocked")
            entry["request_started"] = True
            with transport(request, timeout=timeout) as response:
                body = response.read()
            try:
                envelope = json.loads(body)
            except ValueError:
                envelope = None
            if isinstance(envelope, dict):
                entry["response_model"] = clean(envelope.get("model"), self.client)
            yield BytesIO(body)

        # Scoped to this single-threaded CLI. No change to the production client.
        try:
            with patch.object(qwen, "urlopen", observe):
                started = perf_counter()
                try:
                    result = self.client.generate(messages, config=config)
                finally:
                    entry["model_latency_ms"] = round((perf_counter() - started) * 1000, 3)
            entry.update(inspect_attempt(result, self.case, self.client))
        except KeyboardInterrupt:
            entry["validation"] = "interrupted"
            self.save()
            raise
        self.save()
        return result


def save_json(path, report):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    Path(handle.name).replace(path)


def summarize(cases):
    attempts = [a for c in cases for a in c["attempts"]]
    reported = [a["response_model"] for a in attempts if a["response_model"]]
    if len(set(reported)) > 1:
        consistency = "mismatch"
    elif len(reported) != len(attempts) or not attempts:
        consistency = "unconfirmed"
    else:
        consistency = "same_reported_id"
    return {
        "total_requests": sum(a["request_started"] for a in attempts),
        "initial_requests": sum(a["request_started"] and a["attempt"] == 1 for a in attempts),
        "validation_retries": sum(a["request_started"] and a["attempt"] == 2 for a in attempts),
        "unresolved_attempts": sum(a["validation"] in ("pending", "interrupted") for a in attempts),
        "failed_validation_attempts": sum(a["validation"] == "failed" for a in attempts),
        "provider_or_client_errors": sum(a["validation"] == "not_run" for a in attempts),
        "final_errors": sum(c.get("final_status") == "error" for c in cases),
        "abstentions": sum(c.get("final_status") == "insufficient_evidence" for c in cases),
        "model_consistency": consistency,
    }


def execute(client, cases):
    # An exclusive directory reservation prevents accidental repeat billing.
    OUTPUT.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = {
        "experiment": "mediassist_phase3c", "started_utc": datetime.now(timezone.utc).isoformat(),
        "complete": False, "requested_model": clean(client.model, client),
        "parameters": PARAMS, "input_sha256": FROZEN,
        "review_status": "pending_human_review", "cases": cases,
    }

    def save():
        report["summary"] = summarize(cases)
        save_json(OUTPUT / "results.json", report)

    save()
    for case in cases:
        print(f"Running {case['case_id']} ...", flush=True)
        service = rag.RAGService(Recorder(client, case, save), str(ROOT / "data/index"))
        service.retriever = FrozenRetriever(case)
        result = service.answer_question(case["question"])
        attempts = case["attempts"]
        answer = clean(result["answer"], client)
        case.update(
            initial_validation=attempts[0]["validation"] if attempts else "not_run",
            retried=len(attempts) == 2, final_status=result["status"],
            answer=answer, inline_citations=inline_ids(answer),
            citations=[clean(c, client) for c in result["citations"]],
            error_code=(result.get("error") or {}).get("code"),
            model_latency_ms=round(sum(a["model_latency_ms"] for a in attempts), 3),
        )
        save()
    report["complete"] = all(c.get("final_status") for c in cases)
    save()
    (OUTPUT / "review.md").write_text(review_markdown(report), encoding="utf-8")
    return report


def review_markdown(report):
    def block(text):
        return "\n".join("    " + line for line in text.splitlines()) or "    （空）"

    lines = [
        "# MediAssist AI · Phase 3C 四例人工复核", "",
        "下表标签由评审人填写。格式通过仅表示引用结构有效。按实际主张拆分行，并对照每条引用的原文。",
        "同句多项事实请拆开。一项主张有几个来源时，分别检查每个来源。",
        "可选结论为“直接支持”“部分支持”“无依据”“错误或可能误导”。完整拒答单独评估是否恰当。", "",
        "## 实验记录", "", block(json.dumps(report["summary"], ensure_ascii=False, indent=2)), "",
        "模型 ID 一致只表示服务返回的名称相同，无法证明隐藏的权重快照相同。", "",
    ]
    for case in report["cases"]:
        lines.extend([
            "## " + case["case_id"], "", case["question"], "",
            "候选顺序　" + " → ".join(case["source_ids"]), "",
            f"首次校验 {case['initial_validation']} ／ 重试 {case['retried']} ／ "
            f"最终状态 {case['final_status']} ／ 模型耗时 {case['model_latency_ms']} ms", "",
            "### 服务最终回答", "", block(case["answer"]), "",
            "行内引用（保留重复）　" + json.dumps(case["inline_citations"]), "",
            "引用数组　" + json.dumps(case["citations"]), "",
            "### 人工逐项复核", "",
            "| 主张与行内引用 | 结论 | 支持或反驳的原文及理由 |",
            "|---|---|---|",
        ])
        if case["final_status"] == "ok":
            end = 0
            for group in rag._CITATION_GROUP.finditer(case["answer"]):
                unit = case["answer"][end:group.end()].strip(rag._SEPARATORS)
                unit = unit.replace("|", "／").replace("<", "&lt;").replace("\n", " ")
                unit = unit.replace("[", "&#91;").replace("]", "&#93;")
                lines.append(f"| {unit} | 待复核 | |")
                end = group.end()
        else:
            lines.append("| 拒答是否恰当，或注明技术错误 | 待复核 | |")
        lines.extend(["", "### 模型原始输出与校验记录", ""])
        for a in case["attempts"]:
            lines.extend([f"第 {a['attempt']} 次，校验 {a['validation']}，"
                          f"耗时 {a['model_latency_ms']} ms", "",
                          block(a.get("raw_model_text") or a.get("error_code", "无输出")), ""])
        lines.extend(["### 实际传入的证据", ""])
        for i, e in enumerate(case["evidence"], 1):
            lines.extend([f"#### {i}. {e['source_id']} · {e['document_title']} · p.{e['page']}",
                          "", block(e["text"]), ""])
    lines.extend(["## 复核结论（待填写）", "",
                  "- T04 的两种候选下，记录行为和两个具体作用分别由哪一段直接支持？",
                  "- T09 是否保留多数与全体的差别，避免给出个人处方？",
                  "- T12 是否区分分期描述、检查方法和资料未提供的完整临床标准？",
                  "- 结论仅限这四例。模型标识有差异或不明时，请单独注明。", ""])
    return "\n".join(lines)


def configured_client():
    load_dotenv(ROOT / ".env", override=False)
    client = qwen.QwenClient.from_env()
    if not client.model or not client.base_url:
        raise ValueError("Set QWEN_MODEL and QWEN_BASE_URL in the existing local configuration.")
    try:
        url = urlsplit(client.base_url)
        valid = (url.scheme in ("http", "https") and url.hostname and not url.query
                 and not url.fragment and not url.username and not url.password
                 and url.port != 0)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Check QWEN_BASE_URL. No credentials or query parameters in URLs.")
    if client.api_key and url.scheme != "https" and url.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Use HTTPS for authenticated remote Qwen endpoints.")
    return client


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Offline checks only (default).")
    mode.add_argument("--run", action="store_true", help="Four real requests, at most one validation retry each.")
    args = parser.parse_args(argv)
    try:
        cases = load_cases()
        for case in cases:
            print(case["case_id"], " > ".join(case["source_ids"]))
        if OUTPUT.exists():
            print("Existing phase3c output directory. Refusing a repeat run. Check results.json.")
            return 2
        client = configured_client()
        if not args.run:
            print("Offline checks passed. No API requests. Authentication and connectivity not tested.")
            return 0
        report = execute(client, cases)
    except (ValueError, OSError) as exc:
        if not OUTPUT.exists() and type(exc) is ValueError:
            print(str(exc), file=sys.stderr)
        else:
            print("Cannot complete run. Inspect existing local results before attempting any further calls.",
                  file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted. Review local results before making any further calls.", file=sys.stderr)
        return 130
    summary = report["summary"]
    print(json.dumps(summary, indent=2))
    print("Review data/processed/phase3c/results.json and review.md locally.")
    if (summary["initial_requests"] != 4 or summary["final_errors"] or summary["unresolved_attempts"]
            or summary["model_consistency"] != "same_reported_id"):
        print("Incomplete or uncontrolled results. Do not infer a validated improvement.")
        return 1
    print("Four cases processed. Claim-level review is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
