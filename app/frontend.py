"""Run from the repository root with python -m streamlit run app/frontend.py --server.address 127.0.0.1."""

from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import replace
from queue import Empty, Queue
from threading import Thread
from urllib.parse import urlsplit
from uuid import uuid4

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
from app.mock_rag import DEMO_QUESTION, MockRAGService
from app.tools import run_tool
from app.i18n import error_message, format_file_size, translate as tr
from shared.locales import LANGUAGE_NAMES
from shared.limits import MAX_PDF_PAGES, MAX_PDF_UPLOAD_MB
from shared.contracts import AnswerResult, ErrorInfo, Evidence
from shared.cancellation import CancellationToken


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
        if result.get("error", {}).get("code") == "GENERATION_CANCELLED":
            st.info(tr(locale, "generation_stopped"))
        else:
            show_error(result["error"], locale)
    elif status == "urgent":
        st.error(result["answer"])
    elif status in {"insufficient_evidence", "out_of_scope"}:
        st.warning(result["answer"])
    elif status == "ok":
        st.text(result["answer"])
        st.caption(tr(locale, "response_time", seconds=f"{result['latency_ms'] / 1000:.1f}"))
        with st.expander(tr(locale, "view_citations")):
            for source in cited_evidence(result):
                show_source(source, locale)


def render_chat_sidebar(locale: str) -> None:
    conversations = ensure_conversations(st.session_state, tr(locale, "new_chat"))
    generation_active = st.session_state.get("active_generation") is not None

    if st.sidebar.button(
        tr(locale, "new_chat"),
        key="new_chat_button",
        use_container_width=True,
        disabled=generation_active,
    ):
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
        new_chat = conversation.get("is_new", False)
        title = tr(locale, "new_chat") if new_chat else conversation["title"]
        revision = locale if new_chat else conversation.get("title_revision", 0)
        select_col, actions_col = st.sidebar.columns([0.84, 0.16], gap="small")
        if select_col.button(
            title[:33] + "…" if len(title) > 34 else title,
            key=f"open_chat_{conversation_id}",
            type="primary" if conversation_id == active_id else "secondary",
            use_container_width=True,
            disabled=generation_active,
        ):
            st.session_state["active_conversation_id"] = conversation_id
            st.rerun()

        with actions_col.popover(
            "⋯",
            help=tr(locale, "chat_actions"),
            use_container_width=True,
            disabled=generation_active,
        ):
            title_input = st.text_input(
                tr(locale, "chat_title"),
                value=title,
                max_chars=36,
                # Streamlit keeps the widget's previous value when its key is unchanged.
                key=f"rename_input_{conversation_id}_{revision}",
            )
            if st.button(
                tr(locale, "rename_chat"),
                key=f"rename_chat_{conversation_id}",
                use_container_width=True,
                disabled=generation_active,
            ):
                if rename_conversation(st.session_state, conversation_id, title_input):
                    st.rerun()
                st.warning(tr(locale, "rename_empty"))
            if st.button(
                tr(locale, "delete_chat"),
                key=f"delete_chat_{conversation_id}",
                type="primary",
                use_container_width=True,
                disabled=generation_active,
            ):
                delete_conversation(
                    st.session_state, conversation_id, tr(locale, "new_chat")
                )
                st.rerun()


def _answer_worker(
    backend: AppBackend,
    query: str,
    locale: str,
    cancellation_token: CancellationToken,
    updates: Queue,
    future: Future,
) -> None:
    def on_delta(piece: str) -> None:
        # Do not expose unvalidated partial medical text. Only record activity;
        # the complete answer is shown after citation validation succeeds.
        updates.put(("delta", len(piece)))

    try:
        future.set_result(
            backend.answer_question(
                query,
                response_language=locale,
                cancellation_token=cancellation_token,
                on_delta=on_delta,
            )
        )
    except Exception:
        future.set_exception(RuntimeError("The answer task failed."))


def start_answer_generation(
    backend: AppBackend, query: str, locale: str, conversation_id: str, *, simulate: bool = False,
) -> None:
    if simulate:
        # Never delay normal questions or use the configured model for a simulation.
        backend = replace(backend, rag=MockRAGService(delay_seconds=15))
    cancellation_token = CancellationToken()
    updates: Queue = Queue()
    future: Future = Future()
    task_id = uuid4().hex
    task = {
        "id": task_id,
        "query": query,
        "locale": locale,
        "conversation_id": conversation_id,
        "cancellation_token": cancellation_token,
        "updates": updates,
        "future": future,
        "received_chars": 0,
        "cancel_requested": False,
        "simulate": simulate,
    }
    st.session_state["active_generation"] = task
    worker = Thread(
        target=_answer_worker,
        args=(backend, query, locale, cancellation_token, updates, future),
        name=f"mediassist-answer-{task_id[:8]}",
        daemon=True,
    )
    task["worker"] = worker
    worker.start()


@st.fragment(run_every=0.4)
def render_active_generation(locale: str) -> None:
    task = st.session_state.get("active_generation")
    if task is None:
        return

    while True:
        try:
            kind, value = task["updates"].get_nowait()
        except Empty:
            break
        if kind == "delta":
            task["received_chars"] += value

    if task["future"].done():
        if task["cancel_requested"]:
            result = {
                "status": "error",
                "answer": "",
                "citations": [],
                "evidence": [],
                "insufficient_evidence": False,
                "latency_ms": 0.0,
                "error": BackendError("GENERATION_CANCELLED").info(),
            }
        else:
            result = _finished_answer(task["future"])
        append_turn(
            st.session_state,
            task["conversation_id"],
            task["query"],
            result,
            tr(locale, "new_chat"),
        )
        st.session_state.pop("active_generation", None)
        st.rerun()
        return

    status_key = "generation_streaming" if task["received_chars"] else "generation_searching"
    status_col, stop_col = st.columns([0.82, 0.18], gap="small")
    if task["cancel_requested"]:
        status_col.caption(tr(locale, "stopping_generation"))
    else:
        status_col.caption(tr(locale, "stop_demo_status" if task.get("simulate") else status_key))
        if stop_col.button(
            tr(locale, "stop_generation"),
            key=f"stop_generation_{task['id']}",
            type="primary",
            use_container_width=True,
        ):
            task["cancel_requested"] = True
            # Closing an HTTP response can wait for an in-flight read.
            task["cancellation_token"].cancel(background=True)
            st.rerun(scope="fragment")


def _finished_answer(future: Future) -> AnswerResult:
    try:
        return future.result()
    except Exception:
        return {
            "status": "error",
            "answer": "",
            "citations": [],
            "evidence": [],
            "insufficient_evidence": False,
            "latency_ms": 0.0,
            "error": BackendError("INTERNAL_ERROR").info(),
        }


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

    active_task = st.session_state.get("active_generation")
    if active_task is not None and active_task["conversation_id"] == conversation_id:
        with st.chat_message("user"):
            st.text(active_task["query"])
        if active_task.get("simulate"):
            # Keep Stop beside the simulated turn even in a long chat.
            render_active_generation(locale)
        else:
            with st.chat_message("assistant"):
                status_key = "generation_streaming" if active_task["received_chars"] else "generation_searching"
                st.caption(tr(locale, status_key))

    example = simulate = False
    if demo:
        normal_col, slow_col = st.columns(2)
        example = normal_col.button(tr(locale, "run_example"), disabled=active_task is not None)
        simulate = slow_col.button(tr(locale, "run_stop_demo"), disabled=active_task is not None)
    typed = st.chat_input(
        tr(locale, "ask_placeholder"), disabled=active_task is not None
    )
    query = DEMO_QUESTION if example or simulate else typed
    if query and active_task is None:
        start_answer_generation(backend, query, locale, conversation_id, simulate=simulate)
        st.rerun()


def evidence_tab(backend: AppBackend, locale: str) -> None:
    labels = [tr(locale, "lookup_by_id"), tr(locale, "search_kb")]
    names = {labels[0]: "get_source_evidence", labels[1]: "search_medical_knowledge"}
    label = st.radio(tr(locale, "tool_choice"), labels, horizontal=True)
    with st.form("source_form"):
        value = st.text_input(tr(locale, "source_id") if names[label] == "get_source_evidence"
                              else tr(locale, "search_question"),
                              key=f"tool_value_{names[label]}")
        limit = st.number_input(tr(locale, "max_chunks"), 1, 20, 5) if names[label] == "search_medical_knowledge" else 5
        lookup = st.form_submit_button(
            tr(locale, "lookup"),
            disabled=st.session_state.get("active_generation") is not None,
        )
    if lookup:
        try:
            hits, error = run_tool(backend, names[label], value, limit)
        except BackendError as exc:
            show_error(exc.info(), locale)
        else:
            if error:
                show_error(error, locale)
            elif hits:
                for hit in hits:
                    show_source(hit, locale)
            else:
                st.info(tr(locale, "no_sources"))


def summary_tab(
    backend: AppBackend, demo: bool, locale: str, upload_limit_mb: int | None = None,
) -> None:
    generation_active = st.session_state.get("active_generation") is not None
    effective_limit_mb = upload_limit_mb if upload_limit_mb is not None else min(
        MAX_PDF_UPLOAD_MB, st.get_option("server.maxUploadSize")
    )
    st.caption(tr(locale, "pdf_caption", size=effective_limit_mb, pages=MAX_PDF_PAGES))
    st.caption(tr(locale, "pdf_offline") if demo else tr(locale, "pdf_live"))
    use_sample = False
    if demo:
        st.download_button(tr(locale, "download_sample"), sample_pdf(),
                           "reading-card.pdf", "application/pdf")
    upload_options = {"max_upload_size": upload_limit_mb} if upload_limit_mb is not None else {}
    uploaded = st.file_uploader(
        tr(locale, "upload_label"),
        type=["pdf"],
        key=f"pdf_{st.session_state.get('upload_epoch', 0)}",
        on_change=lambda: (
            st.session_state.pop("summary_result", None),
            st.session_state.pop("summary_metrics", None),
        ),
        **upload_options,
    )
    upload_too_large = uploaded is not None and uploaded.size > effective_limit_mb * 1024 ** 2
    if uploaded is not None and not upload_too_large:
        st.caption(tr(locale, "selected_file_size", size=format_file_size(uploaded.size)))
    if upload_too_large:
        show_error({"code": "PDF_TOO_LARGE", "message": "", "retryable": False}, locale)
    if demo and uploaded is None:
        use_sample = st.button(
            tr(locale, "use_sample"), disabled=generation_active
        )
    generate = st.button(
        tr(locale, "generate_summary"),
        disabled=uploaded is None or upload_too_large or generation_active,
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
    if demo:
        st.markdown(tr(locale, "demo_pdf_summary"))
        missing = st.session_state.get("summary_metrics", {}).get("pages_without_text", [])
        if missing:
            st.warning(tr(locale, "demo_skipped_pages", pages=", ".join(map(str, missing))))
    else:
        st.markdown(result["summary"])
    st.caption(f"{result['latency_ms'] / 1000:.1f} s")
    st.markdown("**" + tr(locale, "summary_points") + "**")
    for item in result["key_points"]:
        st.text(item["text"])
        pages = ", ".join(str(page) for page in item["pages"])
        st.caption(tr(locale, "original_page", pages=pages))


def main(
    *,
    demo_only: bool = False,
    upload_limit_mb: int | None = None,
    backend_factory: Callable[[bool], AppBackend] = build_backend,
) -> None:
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
    demo = demo_only or st.query_params.get("demo") == "1"
    if "backend" not in st.session_state or st.session_state.get("demo") != demo:
        st.session_state["backend"] = backend_factory(demo)
        st.session_state["demo"] = demo
        st.session_state.pop("summary_result", None)
        st.session_state.pop("summary_metrics", None)

    ensure_conversations(st.session_state, tr(locale, "new_chat"))
    render_chat_sidebar(locale)

    # Keep Stop visible near the top of the app while an answer is running.
    active = st.session_state.get("active_generation")
    if active is not None and not active.get("simulate"):
        render_active_generation(locale)

    backend = st.session_state["backend"]
    questions, documents, evidence = st.tabs([
        tr(locale, "tab_qa"), tr(locale, "tab_pdf"), tr(locale, "tab_evidence")
    ])
    with questions:
        question_tab(backend, demo, locale)
    with documents:
        summary_tab(backend, demo, locale, upload_limit_mb)
    with evidence:
        evidence_tab(backend, locale)


if __name__ == "__main__":
    main()
