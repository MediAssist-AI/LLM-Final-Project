"""Loopback-only deterministic fixture for rehearsing the Stop control."""

import sys
from pathlib import Path
from threading import Event

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.backend import AppBackend, build_backend
from app.frontend import main
from app.mock_rag import MockRAGService


STOP_QUESTION = "Stop demonstration"
PARTIAL_TEXT = "Synthetic partial text for the cancellation check"


class SlowDemoRAG(MockRAGService):
    def answer_question(
        self, query, response_language=None, cancellation_token=None, on_delta=None,
    ):
        if query == STOP_QUESTION and cancellation_token is not None:
            released = Event()
            release = released.set
            cancellation_token.register_closer(release)
            try:
                if on_delta is not None:
                    on_delta(PARTIAL_TEXT)
                released.wait(timeout=30)
            finally:
                cancellation_token.unregister_closer(release)
        return super().answer_question(query, response_language, cancellation_token, on_delta)


def build_stop_demo_backend(_demo: bool) -> AppBackend:
    backend = build_backend(mock_rag=True)
    backend.rag = SlowDemoRAG()
    return backend


if __name__ == "__main__":
    if st.get_option("server.address") not in {"127.0.0.1", "localhost", "::1"}:
        st.error("Run this fixture with --server.address 127.0.0.1.")
        st.stop()
    main(demo_only=True, upload_limit_mb=25, backend_factory=build_stop_demo_backend)
