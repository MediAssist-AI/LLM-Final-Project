"""Run from the repository root with python -m streamlit run app/frontend.py."""

from urllib.parse import urlsplit

import streamlit as st

from app.backend import AppBackend, BackendError, build_backend, cited_evidence
from app.conversations import (
    append_turn,
    create_conversation,
    delete_conversation,
    ensure_conversations,
    rename_conversation,
)
from app.demo import sample_pdf
from app.mock_rag import DEMO_QUESTION
from app.tools import run_tool
from app.i18n import error_message, translate as tr
from shared.locales import LANGUAGE_NAMES
from shared.limits import MAX_PDF_UPLOAD_BYTES
from shared.contracts import AnswerResult, ErrorInfo, Evidence


def show_error(error: ErrorInfo, locale: str) -> None:
    message = error_message(locale, error["code"])
    st.error(f"{message} ({error['code']})")


def show_source(source: Evidence, locale: str) -> None:
    st.caption(tr(locale, "source_meta", source_id=source["source_id"],
                  document_title=source["document_title"], page=source["page"]))
    st.text(source["text"])
    url = source.get("source_url")
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return
    if parts.scheme in {"http", "https"} and parts.hostname:
        st.link_button(tr(locale, "open_source"), url)


def show_answer(result: AnswerResult, locale: str) -> None:
    status = result["status"]
    if status == "error":
        show_error(result["error"], locale)
    elif status == "urgent":
        st.error(result["answer"])
    elif status in {"insufficient_evidence", "out_of_scope"}:
        st.warning(result["answer"])
    elif status == "ok":
        st.text(result["answer"])
        with st.expander(tr(locale, "view_citations")):
            for source in cited_evidence(result):
                show_source(source, locale)


def render_chat_sidebar(locale: str) -> None:
    conversations = ensure_conversations(st.session_state, tr(locale, "new_chat"))

    if st.sidebar.button(tr(locale, "new_chat"), key="new_chat_button", use_container_width=True):
        create_conversation(st.session_state, tr(locale, "new_chat"))
        st.rerun()

    st.sidebar.markdown("**" + tr(locale, "chat_history") + "**")
    st.sidebar.caption(tr(locale, "history_session_note"))
    st.sidebar.markdown(
        """
        <style>
        [data-testid="stSidebar"] [data-testid="stHorizontalBlock"]:has([data-testid="stPopover"])
        [data-testid="stPopover"] button[data-testid="stPopoverButton"] {
            opacity: 0;
            pointer-events: none;
            transition: opacity 120ms ease-in-out;
        }
        [data-testid="stSidebar"] [data-testid="stHorizontalBlock"]:has([data-testid="stPopover"]):hover
        [data-testid="stPopover"] button[data-testid="stPopoverButton"] {
            opacity: 1;
            pointer-events: auto;
        }
        @media (hover: none) {
            [data-testid="stSidebar"] [data-testid="stHorizontalBlock"]:has([data-testid="stPopover"])
            [data-testid="stPopover"] button[data-testid="stPopoverButton"] {
                opacity: 1;
                pointer-events: auto;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    active_id = st.session_state["active_conversation_id"]
    for conversation_id, conversation in list(conversations.items()):
        title = conversation.get("title") or tr(locale, "new_chat")
        if len(title) > 34:
            title = title[:33] + "…"
        select_col, actions_col = st.sidebar.columns([0.84, 0.16], gap="small")
        if select_col.button(
            title,
            key=f"open_chat_{conversation_id}",
            type="primary" if conversation_id == active_id else "secondary",
            use_container_width=True,
        ):
            st.session_state["active_conversation_id"] = conversation_id
            st.rerun()

        with actions_col.popover(
            "⋯",
            help=tr(locale, "chat_actions"),
            use_container_width=True,
        ):
            title_input = st.text_input(
                tr(locale, "chat_title"),
                value=conversation.get("title") or tr(locale, "new_chat"),
                max_chars=36,
                key=f"rename_input_{conversation_id}",
            )
            if st.button(
                tr(locale, "rename_chat"),
                key=f"rename_chat_{conversation_id}",
                use_container_width=True,
            ):
                if rename_conversation(st.session_state, conversation_id, title_input):
                    st.rerun()
                st.warning(tr(locale, "rename_empty"))
            if st.button(
                tr(locale, "delete_chat"),
                key=f"delete_chat_{conversation_id}",
                type="primary",
                use_container_width=True,
            ):
                delete_conversation(
                    st.session_state, conversation_id, tr(locale, "new_chat")
                )
                st.rerun()


def question_tab(backend: AppBackend, demo: bool, locale: str) -> None:
    if demo:
        st.caption(tr(locale, "demo_caption"))
    elif backend.rag is None:
        st.info(tr(locale, "index_unavailable"))

    conversation_id = st.session_state["active_conversation_id"]
    conversation = st.session_state["conversations"][conversation_id]

    for turn in conversation["turns"]:
        with st.chat_message("user"):
            st.text(turn["question"])
        with st.chat_message("assistant"):
            show_answer(turn["result"], locale)

    example = demo and st.button(tr(locale, "run_example"))
    typed = st.chat_input(tr(locale, "ask_placeholder"))
    query = DEMO_QUESTION if example else typed
    if query:
        with st.chat_message("user"):
            st.text(query)
        with st.chat_message("assistant"):
            with st.spinner(tr(locale, "query_spinner")):
                result = backend.answer_question(query, response_language=locale)
            show_answer(result, locale)
        append_turn(
            st.session_state,
            conversation_id,
            query,
            result,
            tr(locale, "new_chat"),
        )
        st.rerun()


def evidence_tab(backend: AppBackend, locale: str) -> None:
    labels = [tr(locale, "lookup_by_id"), tr(locale, "search_kb")]
    names = {labels[0]: "get_source_evidence", labels[1]: "search_medical_knowledge"}
    label = st.radio(tr(locale, "tool_choice"), labels, horizontal=True)
    with st.form(f"source_form_{st.session_state.get('upload_epoch', 0)}"):
        value = st.text_input(tr(locale, "source_id") if names[label] == "get_source_evidence"
                              else tr(locale, "search_question"),
                              key=f"tool_value_{names[label]}_{st.session_state.get('upload_epoch', 0)}")
        limit = st.number_input(tr(locale, "max_chunks"), 1, 20, 5) if names[label] == "search_medical_knowledge" else 5
        lookup = st.form_submit_button(tr(locale, "lookup"))
    if lookup:
        try:
            hits, message = run_tool(backend, names[label], value, limit)
        except BackendError as exc:
            show_error(exc.info(), locale)
        else:
            if message:
                st.info(message if locale == "zh-CN" else tr(locale, "no_sources"))
            for hit in hits:
                show_source(hit, locale)
            if not hits and not message:
                st.info(tr(locale, "no_sources"))


def summary_tab(backend: AppBackend, demo: bool, locale: str) -> None:
    st.caption(tr(locale, "pdf_caption"))
    st.caption(tr(locale, "pdf_offline") if demo else tr(locale, "pdf_live"))
    use_sample = False
    if demo:
        st.download_button(tr(locale, "download_sample"), sample_pdf(),
                           "reading-card.pdf", "application/pdf")
    uploaded = st.file_uploader(
        tr(locale, "upload_label"),
        type=["pdf"],
        key=f"pdf_{st.session_state.get('upload_epoch', 0)}",
        on_change=lambda: (
            st.session_state.pop("summary_result", None),
            st.session_state.pop("summary_metrics", None),
        ),
    )
    upload_too_large = uploaded is not None and uploaded.size > MAX_PDF_UPLOAD_BYTES
    if uploaded is not None and not upload_too_large:
        st.caption(tr(locale, "selected_file_size", size=f"{uploaded.size / (1024 ** 2):,.1f}"))
    if upload_too_large:
        st.error(tr(locale, "error_PDF_TOO_LARGE"))
    if demo and uploaded is None:
        use_sample = st.button(tr(locale, "use_sample"))
    generate = st.button(
        tr(locale, "generate_summary"),
        disabled=uploaded is None or upload_too_large,
    )
    if generate or use_sample:
        with st.spinner(tr(locale, "query_spinner")):
            summary_result, summary_metrics = backend.summarize_document_v2_with_metrics(
                sample_pdf() if use_sample else uploaded,
                "reading-card.pdf" if use_sample else uploaded.name,
                response_language=locale,
            )
            st.session_state["summary_result"] = summary_result
            st.session_state["summary_metrics"] = summary_metrics
        if not use_sample:
            st.session_state["upload_epoch"] = st.session_state.get("upload_epoch", 0) + 1
            st.rerun()
    result = st.session_state.get("summary_result")
    if not result:
        return
    if result["status"] == "error":
        show_error(result["error"], locale)
        return
    st.subheader(result["document_title"])
    st.markdown(result["summary"])
    st.caption(f"{result['latency_ms'] / 1000:.1f} s")
    st.markdown("**" + tr(locale, "summary_points") + "**")
    for item in result["key_points"]:
        st.text(item["text"])
        pages = ", ".join(str(page) for page in item["pages"])
        st.caption(tr(locale, "original_page", pages=pages))


def main() -> None:
    st.set_page_config(page_title="MediAssist AI", page_icon="📖", layout="wide")
    if "locale" not in st.session_state:
        st.session_state["locale"] = "en"
    st.sidebar.selectbox(
        tr(st.session_state["locale"], "language"),
        options=list(LANGUAGE_NAMES),
        format_func=lambda code: LANGUAGE_NAMES[code],
        key="locale",
    )
    locale = st.session_state["locale"]
    if locale == "ar":
        st.markdown("<style>.stApp, .stMarkdown, .stText, label {direction:rtl;text-align:right}</style>",
                    unsafe_allow_html=True)
    st.title(tr(locale, "title"))
    st.caption(tr(locale, "subtitle"))

    # Developer-only offline fixture: open the app with ?demo=1.
    # It is intentionally not exposed as a user-facing sidebar toggle.
    demo = st.query_params.get("demo") == "1"
    if "backend" not in st.session_state or st.session_state.get("demo") != demo:
        st.session_state["backend"] = build_backend(mock_rag=demo)
        st.session_state["demo"] = demo
        st.session_state.pop("summary_result", None)
        st.session_state.pop("summary_metrics", None)

    ensure_conversations(st.session_state, tr(locale, "new_chat"))
    render_chat_sidebar(locale)

    backend = st.session_state["backend"]
    questions, documents, evidence = st.tabs([
        tr(locale, "tab_qa"), tr(locale, "tab_pdf"), tr(locale, "tab_evidence")
    ])
    with questions:
        question_tab(backend, demo, locale)
    with documents:
        summary_tab(backend, demo, locale)
    with evidence:
        evidence_tab(backend, locale)


if __name__ == "__main__":
    main()
