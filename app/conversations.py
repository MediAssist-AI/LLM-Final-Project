"""Session-scoped conversation state for the Streamlit chat sidebar.

Conversation data stays in the current Streamlit browser session. It is not
written to a shared server database, which avoids mixing different visitors'
questions when the demo is deployed without user authentication.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4


def create_conversation(state: Any, title: str) -> str:
    conversations = state.setdefault("conversations", {})
    conversation_id = uuid4().hex
    conversations[conversation_id] = {
        "title": title,
        "turns": [],
        "is_new": True,
        "title_revision": 0,
    }
    state["active_conversation_id"] = conversation_id
    return conversation_id


def ensure_conversations(state: Any, default_title: str) -> dict:
    conversations = state.get("conversations")
    if not isinstance(conversations, dict):
        conversations = {}
        state["conversations"] = conversations

    if not conversations:
        create_conversation(state, default_title)
        conversations = state["conversations"]

    active_id = state.get("active_conversation_id")
    if active_id not in conversations:
        state["active_conversation_id"] = next(reversed(conversations))

    return conversations


def append_turn(
    state: Any,
    conversation_id: str,
    question: str,
    result: dict,
    default_title: str,
    title_limit: int = 36,
) -> bool:
    conversations = state.get("conversations", {})
    conversation = conversations.get(conversation_id)
    if conversation is None:
        return False

    conversation.setdefault("turns", []).append({
        "question": question,
        "result": result,
    })
    if conversation.get("is_new", False):
        title = " ".join(question.split())
        if len(title) > title_limit:
            title = title[: title_limit - 1].rstrip() + "…"
        conversation["title"] = title or default_title
        conversation["is_new"] = False
        conversation["title_revision"] = conversation.get("title_revision", 0) + 1
    return True


def rename_conversation(
    state: Any,
    conversation_id: str,
    title: str,
    title_limit: int = 36,
) -> bool:
    """Rename one conversation and prevent its first question from replacing the title."""
    conversation = state.get("conversations", {}).get(conversation_id)
    if conversation is None:
        return False

    normalized_title = " ".join(str(title).split())
    if not normalized_title:
        return False
    if len(normalized_title) > title_limit:
        normalized_title = normalized_title[: title_limit - 1].rstrip() + "…"

    conversation["title"] = normalized_title
    conversation["title_revision"] = conversation.get("title_revision", 0) + 1
    conversation["is_new"] = False
    return True


def delete_conversation(state: Any, conversation_id: str, default_title: str) -> bool:
    conversations = state.get("conversations", {})
    if conversation_id not in conversations:
        return False

    del conversations[conversation_id]
    if not conversations:
        create_conversation(state, default_title)
    elif state.get("active_conversation_id") == conversation_id:
        state["active_conversation_id"] = next(reversed(conversations))
    return True
