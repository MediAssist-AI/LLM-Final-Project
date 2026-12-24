import json
import unittest
from pathlib import Path

from workspace.knowledge import read, search


class WorkspaceKnowledgeTests(unittest.TestCase):
    def test_patient_questions_retrieve_relevant_passages(self):
        questions = {
            "糖尿病患者每天怎样检查双脚？": "check your feet every day",
            "糖尿病足能泡脚吗？": "don't soak your feet",
            "血糖监测有什么用？": "why is monitoring important",
            "我在家多久测一次血糖？": "how often to monitor",
            "低血糖有哪些症状？": "shaking",
            "突然低血糖该怎么办？": "15-15 rule",
            "平时饮食怎么搭配？": "meal plan",
            "糖尿病患者怎么开始运动？": "start small",
            "胰岛素泵怎么用？": "an insulin pump",
            "How to treat hypoglycemia?": "15-15 rule",
            "Blood glucose monitoring": "how often to monitor",
            "diabetic foot care": "check your feet every day",
        }
        for question, phrase in questions.items():
            with self.subTest(question=question):
                hits = search(question)
                self.assertTrue(hits)
                self.assertIn(phrase, " ".join(read(hits[0]["id"])["text"].lower().split()))

    def test_search_returns_short_stable_previews(self):
        hits = search("胰岛素")
        self.assertEqual(len(hits), 6)
        self.assertEqual(hits, search("胰岛素"))
        self.assertEqual(len({hit["id"] for hit in hits}), len(hits))
        for hit in hits:
            self.assertNotIn("text", hit)
            source = read(hit["id"])
            for key in ("id", "page", "title", "review_status"):
                self.assertEqual(hit[key], source[key])
            self.assertTrue(0 < len(hit["snippet"]) <= 180)
            self.assertIn(hit["snippet"], " ".join(source["text"].split()))

    def test_verbatim_sources_and_neighbors_across_pages_but_not_documents(self):
        path = Path(__file__).resolve().parents[1] / "data/index/pilot_metadata.jsonl"
        with path.open(encoding="utf-8") as stream:
            rows = list(map(json.loads, stream))
        for i, row in enumerate(rows):
            source = read(row["source_id"])
            self.assertEqual(source["id"], row["source_id"])
            self.assertEqual(source["text"], row["text"])
            self.assertEqual(source["url"], row["source_url"])
            self.assertEqual(source["title"], row["document_title"])
            self.assertEqual(source["page"], row["page"])
            self.assertEqual(source["review_status"], row["review_status"])
            for key, pos in (("previous_id", i - 1), ("next_id", i + 1)):
                neighbor = rows[pos] if 0 <= pos < len(rows) else None
                if neighbor and neighbor["document_id"] == row["document_id"]:
                    self.assertEqual(source[key], neighbor["source_id"])
                else:
                    self.assertIsNone(source[key])

    def test_bad_queries_and_ids(self):
        for query in ("", "  ", "乳腺癌怎么办？", "qwertyuiop"):
            self.assertEqual(search(query), [])
        for source_id in ("", "../data", "doc999-p001-c001", None, []):
            with self.assertRaises(ValueError):
                read(source_id)

    def test_read_result_is_detached_from_cache(self):
        source = read(search("低血糖")[0]["id"])
        source["text"] = ""
        self.assertTrue(read(source["id"])["text"])
