"""Run from the repository root with python -m streamlit run app/frontend.py."""

import streamlit as st

from app.backend import AppBackend, BackendError, build_backend, cited_evidence
from app.mock_rag import DEMO_QUESTION
from shared.contracts import AnswerResult, ErrorInfo, Evidence


def show_error(error: ErrorInfo) -> None:
    st.error(f"{error['message']}（{error['code']}）")


def show_source(source: Evidence) -> None:
    st.caption(f"{source['source_id']} · {source['document_title']} · 第 {source['page']} 页")
    st.text(source["text"])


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
        st.info(f"虚构数据联调。可输入“{DEMO_QUESTION}”查看带页码的示例回答。")
    elif backend.rag is None:
        st.info("医学知识库尚未就绪。可在侧栏启用虚构数据体验引用展示。")

    history = st.session_state.setdefault("turns", [])
    for question, result in history:
        with st.chat_message("user"):
            st.text(question)
        with st.chat_message("assistant"):
            show_answer(result)
    query = st.chat_input("询问 2 型糖尿病健康教育资料中的内容")
    if query:
        with st.chat_message("user"):
            st.text(query)
        with st.chat_message("assistant"):
            with st.spinner("正在查询资料…"):
                result = backend.answer_question(query)
            show_answer(result)
        history.append((query, result))

    with st.expander("按来源编号核对原文"):
        with st.form("source_form"):
            source_id = st.text_input("来源编号")
            lookup = st.form_submit_button("查找来源")
        if lookup:
            try:
                source = backend.get_source_evidence(source_id)
            except BackendError as exc:
                show_error(exc.info())
            else:
                if source is None:
                    st.info("未找到来源。")
                else:
                    show_source(source)


def summary_tab(backend: AppBackend) -> None:
    st.caption("请上传公开教育资料或虚构文件。生成摘要时，抽取的正文会发送至所配置的模型服务。")
    uploaded = st.file_uploader(
        "选择带文字层的 PDF",
        type=["pdf"],
        on_change=lambda: st.session_state.pop("summary_result", None),
    )
    if st.button("生成摘要", disabled=uploaded is None):
        with st.spinner("正在提取页面并生成摘要…"):
            st.session_state["summary_result"] = backend.summarize_document(
                uploaded.getvalue(), uploaded.name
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
    st.caption("2 型糖尿病健康教育 · 如有紧急症状，请立即联系当地急救服务。")
    demo = st.sidebar.toggle("使用虚构问答数据", value=False)
    if "backend" not in st.session_state or st.session_state["demo"] != demo:
        st.session_state["backend"] = build_backend(mock_rag=demo)
        st.session_state["demo"] = demo
        st.session_state.pop("turns", None)
    backend = st.session_state["backend"]
    questions, documents = st.tabs(["知识问答", "PDF 摘要"])
    with questions:
        question_tab(backend, demo)
    with documents:
        summary_tab(backend)


if __name__ == "__main__":
    main()
