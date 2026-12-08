import unittest

from app.conversations import (
    append_turn,
    create_conversation,
    delete_conversation,
    ensure_conversations,
)


class ConversationStateTests(unittest.TestCase):
    def setUp(self):
        self.state = {}

    def test_ensure_creates_first_conversation(self):
        conversations = ensure_conversations(self.state, "New chat")
        self.assertEqual(len(conversations), 1)
        active = self.state["active_conversation_id"]
        self.assertEqual(conversations[active]["title"], "New chat")
        self.assertEqual(conversations[active]["turns"], [])

    def test_new_conversation_becomes_active(self):
        first = create_conversation(self.state, "New chat")
        second = create_conversation(self.state, "New chat")
        self.assertNotEqual(first, second)
        self.assertEqual(self.state["active_conversation_id"], second)
        self.assertEqual(len(self.state["conversations"]), 2)

    def test_first_question_sets_title_and_turn(self):
        conversation_id = create_conversation(self.state, "New chat")
        result = {"status": "ok", "answer": "A short answer"}
        self.assertTrue(append_turn(
            self.state, conversation_id, "  What is HbA1c?  ", result, "New chat"
        ))
        conversation = self.state["conversations"][conversation_id]
        self.assertEqual(conversation["title"], "What is HbA1c?")
        self.assertEqual(conversation["turns"][0]["question"], "  What is HbA1c?  ")
        self.assertEqual(conversation["turns"][0]["result"], result)

    def test_long_title_is_truncated(self):
        conversation_id = create_conversation(self.state, "New chat")
        question = "A" * 100
        append_turn(self.state, conversation_id, question, {}, "New chat", title_limit=20)
        self.assertEqual(len(self.state["conversations"][conversation_id]["title"]), 20)
        self.assertTrue(self.state["conversations"][conversation_id]["title"].endswith("…"))

    def test_deleting_active_conversation_selects_another(self):
        first = create_conversation(self.state, "First")
        second = create_conversation(self.state, "Second")
        self.assertTrue(delete_conversation(self.state, second, "New chat"))
        self.assertNotIn(second, self.state["conversations"])
        self.assertEqual(self.state["active_conversation_id"], first)

    def test_deleting_last_conversation_creates_a_blank_one(self):
        conversation_id = create_conversation(self.state, "New chat")
        self.assertTrue(delete_conversation(self.state, conversation_id, "New chat"))
        self.assertEqual(len(self.state["conversations"]), 1)
        active = self.state["active_conversation_id"]
        self.assertNotEqual(active, conversation_id)
        self.assertEqual(self.state["conversations"][active]["turns"], [])

    def test_deleting_unknown_conversation_is_a_noop(self):
        self.assertFalse(delete_conversation(self.state, "missing", "New chat"))


if __name__ == "__main__":
    unittest.main()
