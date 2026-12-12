import json
import unittest

from rag.prompts_v2_final import SYSTEM_PROMPT, build_messages


class EvidenceGroundingPromptTests(unittest.TestCase):
    def setUp(self):
        self.evidence = [
            {
                "source_id": "direct-p001-c001",
                "document_title": "Direct source",
                "source_organization": "CDC",
                "page": 1,
                "text": "Keep a record of when, what, and how much you eat to identify patterns.",
                "score": 0.61,
            },
            {
                "source_id": "background-p001-c001",
                "document_title": "Background source",
                "source_organization": "CDC",
                "page": 1,
                "text": "A meal plan helps keep blood sugar in a target range.",
                "score": 0.70,
            },
        ]

    def test_prompt_prioritizes_direct_evidence_over_similarity_rank(self):
        self.assertIn("Prefer the passage that directly states", SYSTEM_PROMPT)
        self.assertIn("Do not use a source merely because its similarity score is high", SYSTEM_PROMPT)
        self.assertIn("Use the smallest sufficient set", SYSTEM_PROMPT)

    def test_prompt_requires_claim_level_citations_and_no_extra_claims(self):
        self.assertIn("Every substantive medical claim must be followed immediately", SYSTEM_PROMPT)
        self.assertIn("Do not add adjacent advice", SYSTEM_PROMPT)
        self.assertIn("answer only that part", SYSTEM_PROMPT)

    def test_built_messages_keep_all_retrieved_evidence_and_source_ids(self):
        messages = build_messages(
            "Why does recording food intake help?",
            self.evidence,
            "en",
        )
        payload = json.loads(messages[1]["content"])
        self.assertEqual(payload["question"], "Why does recording food intake help?")
        self.assertEqual(
            [item["source_id"] for item in payload["evidence"]],
            ["direct-p001-c001", "background-p001-c001"],
        )
        self.assertIn("Write the entire response in English.", messages[0]["content"])


if __name__ == "__main__":
    unittest.main()
