"""Run from the repository root with python -m streamlit run app/frontend.py."""

import streamlit as st
from urllib.parse import urlsplit

from app.backend import AppBackend, BackendError, build_backend, cited_evidence
from app.demo import sample_pdf
from app.mock_rag import DEMO_QUESTION
from app.tools import run_tool
from shared.contracts import AnswerResult, ErrorInfo, Evidence


def show_error(error: ErrorInfo) -> None:
    st.error(f"{error['message']}（{error['code']}）")


def show_source(source: Evidence) -> None:
    st.caption(f"{source['source_id']} · {source['document_title']} · 第 {source['page']} 页")
    st.text(source["text"])
    url = source.get("source_url")
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return
    if parts.scheme in {"http", "https"} and parts.hostname:
        st.link_button("打开来源资料", url)


def show_answer(result: AnswerResult) -> None:
    status = result["status"]
    if status == "error":
        show_error(result["error"])
    elif status == "urgent":
        st.error(result["answer"])
    elif status in {"insufficient_evidence", "out_of_scope"}:
        st.warning(result["answer"])
    elif status == "ok":
        st.text(result["answer"])
        with st.expander("查看引用原文"):
            for source in cited_evidence(result):
                show_source(source)


def question_tab(backend: AppBackend, demo: bool) -> None:
    if demo:
        st.caption("示例问答使用虚构资料，可展开引用核对原文。")
    elif backend.rag is None:
        st.info("医学知识库尚未就绪。可在侧栏启用虚构数据体验引用展示。")

    history = st.session_state.setdefault("turns", [])
    for question, result in history:
        with st.chat_message("user"):
            st.text(question)
        with st.chat_message("assistant"):
            show_answer(result)
    example = demo and st.button("提问：" + DEMO_QUESTION)
    typed = st.chat_input("询问 2 型糖尿病健康教育资料中的内容")
    query = DEMO_QUESTION if example else typed
    if query:
        with st.chat_message("user"):
            st.text(query)
        with st.chat_message("assistant"):
            with st.spinner("正在查询资料…"):
                result = backend.answer_question(query)
            show_answer(result)
        history.append((query, result))


def evidence_tab(backend: AppBackend) -> None:
    names = {"按编号查原文": "get_source_evidence", "检索知识库": "search_medical_knowledge"}
    label = st.radio("选择工具", list(names), horizontal=True)
    with st.form(f"source_form_{st.session_state.get('upload_epoch', 0)}"):
        value = st.text_input("来源编号" if label == "按编号查原文" else "检索问题",
                              key=f"tool_value_{names[label]}_{st.session_state.get('upload_epoch', 0)}")
        limit = st.number_input("最多返回的片段", 1, 20, 5) if label == "检索知识库" else 5
        lookup = st.form_submit_button("查询")
    if lookup:
        try:
            hits, message = run_tool(backend, names[label], value, limit)
        except BackendError as exc:
            show_error(exc.info())
        else:
            if message:
                st.info(message)
            for hit in hits:
                show_source(hit)

def summary_tab(backend: AppBackend, demo: bool) -> None:
    st.caption("请使用公开或虚构的文字型 PDF，最多 10 MiB、30 页。")
    st.caption("离线模式按物理页摘录原文。" if demo else "生成摘要时，正文将发送至配置的模型服务。")
    use_sample = False
    if demo:
        st.download_button("下载两页示例 PDF", sample_pdf(), "reading-card.pdf", "application/pdf")
    uploaded = st.file_uploader(
        "选择带文字层的 PDF",
        type=["pdf"],
        key=f"pdf_{st.session_state.get('upload_epoch', 0)}",
        on_change=lambda: st.session_state.pop("summary_result", None),
    )
    if demo and uploaded is None:
        use_sample = st.button("使用两页示例生成摘要")
    if st.button("生成摘要", disabled=uploaded is None) or use_sample:
        with st.spinner("正在提取页面并生成摘要…"):
            st.session_state["summary_result"] = backend.summarize_document(
                sample_pdf() if use_sample else uploaded.getvalue(),
                "reading-card.pdf" if use_sample else uploaded.name,
            )
    result = st.session_state.get("summary_result")
    if not result:
        return
    if result["status"] == "error":
        show_error(result["error"])
        return
    st.subheader(result["document_title"])
    st.text(result["summary"])
    st.markdown("**要点与原文页码**")
    for item in result["key_points"]:
        st.text(item["text"])
        st.caption("原文第 " + "、".join(str(page) for page in item["pages"]) + " 页")


def main() -> None:
    st.set_page_config(page_title="MediAssist AI", page_icon="📖")
    st.title("MediAssist AI")
    st.caption("2 型糖尿病健康教育 · 仅供资料阅读，如有紧急症状请联系当地急救服务。")
    demo = st.sidebar.toggle("离线演示", value=st.query_params.get("demo") == "1")
    if "backend" not in st.session_state or st.session_state["demo"] != demo:
        st.session_state["backend"] = build_backend(mock_rag=demo)
        st.session_state["demo"] = demo
        st.session_state.pop("turns", None)
        st.session_state.pop("summary_result", None)
    if st.sidebar.button("清空本次会话"):
        st.session_state.pop("turns", None)
        st.session_state.pop("summary_result", None)
        st.session_state["upload_epoch"] = st.session_state.get("upload_epoch", 0) + 1
        st.rerun()
    backend = st.session_state["backend"]
    questions, documents, evidence = st.tabs(["知识问答", "PDF 摘要", "证据工具"])
    with questions:
        question_tab(backend, demo)
    with documents:
        summary_tab(backend, demo)
    with evidence:
        evidence_tab(backend)


if __name__ == "__main__":
    main()
