"""Offline retrieval over the English pilot corpus; not medically reviewed."""

import json
import re
from functools import lru_cache
from math import log1p
from pathlib import Path

_METADATA = Path(__file__).resolve().parents[1] / "data/index/pilot_metadata.jsonl"

# Expand concepts, not entire questions. Keep phrases such as 'low blood sugar'
# together so a request about a low doesn't match every mention of glucose.
_CONCEPTS = {
    r"[泡洗][脚足]": ("wash your feet", "soak your feet"),
    r"脚?趾甲|指甲": ("trim your toenails", "toenails"),
    r"糖尿病足|足部|足病|双足|脚|\b(feet|foot)\b": ("feet", "foot", "check your feet"),
    r"鞋|袜|赤脚|光脚": ("shoes", "socks", "barefoot"),
    r"溃疡|伤口|破皮|水泡|水疱": ("ulcer", "ulcers", "blisters", "wound"),
    r"麻木|神经病变|神经损伤|neuropathy": ("nerve damage", "numbness"),
    r"胰高血糖素|胰升糖素": ("glucagon",),
    r"低血糖|血糖[太过偏很]?低|hypoglyca?emia|low blood (sugar|glucose)": ("low blood sugar", "hypoglycemia"),
    r"高血糖|血糖[太过偏很]?高|hyperglyca?emia|high blood (sugar|glucose)": ("high blood sugar", "blood sugar is high"),
    r"补糖|15[- ]15": ("15-15 rule",),
    r"手抖|出汗|心慌|头晕": ("shaking", "sweating", "dizziness"),
    r"吃什么能升糖": ("foods to treat",),
    r"测.{0,4}血糖|查血糖|血糖.{0,4}测|血糖仪|监测|monitor(ing)?|check (my |your )?blood (sugar|glucose)": (
        "monitoring", "monitor", "check your blood sugar",
    ),
    r"运动前后|运动前|运动后": ("before and after", "active"),
    r"血糖|blood (sugar|glucose)": ("blood sugar", "blood glucose"),
    r"糖化血红蛋白|hba1c": ("a1c",),
    r"记录|跟踪": ("track",),
    r"饮食|膳食|吃什么|怎么吃|怎样吃|吃饭|营养|食谱|食物|三餐|diet": ("healthy eating", "meal plan", "nutrition"),
    r"主食|碳水|carbohydrates": ("carbs", "carbohydrates"),
    r"水果": ("fruit", "fruits"),
    r"蔬菜": ("vegetables", "veggies"),
    r"运动|锻炼|活动|exercise": ("exercise", "active", "physical activity"),
    r"散步|走路|步行": ("walk", "walking"),
    r"压力|焦虑|情绪|心理": ("stress", "mood"),
    r"眼|视力|视网膜": ("eyes", "vision", "retinopathy", "eye exam"),
    r"心血管|心脏|心脏病|心梗": ("heart", "heart disease"),
    r"中风|卒中": ("stroke",),
    r"血压": ("blood pressure",),
    r"胆固醇|血脂": ("cholesterol",),
    r"胰岛素": ("insulin",),
    r"注射|打针": ("inject", "injection", "shots"),
    r"泵": ("pump",),
    r"漏服|漏吃|漏了|忘记吃|忘吃": ("miss a dose", "forgetting"),
    r"药|medications?": ("medicines", "medicine"),
    r"副作用|不良反应": ("side effects",),
}
_STOP = set("and are can care diabetes diabetic for have how should the what when where why with you your".split())


def _terms(query: str) -> list[str]:
    # Match specific concepts first (e.g. 高血糖 instead of a second, generic 血糖).
    terms = set()
    rest = query
    for pattern, expansions in _CONCEPTS.items():
        rest, count = re.subn(pattern, " ", rest)
        if count:
            terms.update(expansions)
    terms.update(set(re.findall(r"[a-z][a-z0-9]{2,}", rest)) - _STOP)
    if "hypoglycemia" in terms:
        if re.search(r"夜间|夜里|晚上|半夜", query):
            terms.update(("nighttime", "overnight"))
        if re.search(r"急救|处理|应对|纠正|缓解|治疗|怎么办|补糖|吃什么|treat|what to do", query):
            terms.update(("treatment", "treat low blood sugar"))
        if re.search(r"症状|表现|征兆|识别", query):
            terms.add("symptoms")
        if re.search(r"原因|诱因|为什么", query):
            terms.add("causes")
    return sorted(terms)


@lru_cache(maxsize=1)
def _corpus() -> dict:
    with _METADATA.open(encoding="utf-8") as stream:
        rows = sorted(map(json.loads, stream), key=lambda r: r["source_id"])
    records = {}
    previous = None
    for row in rows:
        source_id = row["source_id"]
        if previous and previous["document_id"] != row["document_id"]:
            previous = None
        record = {
            "id": source_id,
            "title": row["document_title"],
            "page": row["page"],
            "organization": row["source_organization"],
            "url": row["source_url"],
            "document_id": row["document_id"],
            "review_status": row["review_status"],
            "quality_decision": row["quality_decision"],
            "text": row["text"],
            "previous_id": previous["id"] if previous else None,
            "next_id": None,
        }
        if previous:
            previous["next_id"] = source_id
        records[source_id] = previous = record
    return records


def search(query: str) -> list[dict]:
    """Return up to six passage previews, never the full cached records."""
    terms = _terms(query.lower())
    if not terms:
        return []
    records = _corpus()
    texts = {key: " ".join(row["text"].split()) for key, row in records.items()}
    scores = dict.fromkeys(records, 0.0)
    matches = {key: [] for key in records}
    anchors = dict.fromkeys(records, (0.0, 0))
    for term in terms:
        pattern = re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE)
        hits = {}
        for key, text in texts.items():
            match = pattern.search(text)
            if match:
                hits[key] = (match.start(), len(pattern.findall(text)))
        # Rare matches (e.g. 'miss a dose') are more useful than common ones.
        idf = log1p(len(records) / (1 + len(hits)))
        for key, (offset, count) in hits.items():
            in_title = pattern.search(records[key]["title"])
            weight = idf * (1 + log1p(count) + (0.8 if in_title else 0))
            scores[key] += weight
            matches[key].append(term)
            if weight > anchors[key][0]:
                anchors[key] = (weight, offset)

    results = []
    for key in sorted(scores, key=scores.get, reverse=True)[:6]:
        if not scores[key]:
            break
        row = records[key]
        start = max(0, anchors[key][1] - 45)
        if start:
            start = texts[key].find(" ", start, anchors[key][1]) + 1 or start
        preview = {field: row[field] for field in ("id", "title", "page", "organization", "review_status")}
        preview["matches"] = matches[key]
        preview["snippet"] = texts[key][start:start + 180]
        results.append(preview)
    return results


def read(source_id: str) -> dict:
    """Resolve an exact local chunk ID; neighbor links stay in the same source."""
    if not isinstance(source_id, str) or source_id not in _corpus():
        raise ValueError("Unknown source ID")
    return _corpus()[source_id].copy()
