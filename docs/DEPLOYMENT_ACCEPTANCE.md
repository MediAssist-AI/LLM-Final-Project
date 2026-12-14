# 部署与联调验收状态

核验日期：2026-12-14

## 公网部署

| 项目 | 状态 | 核验结果 |
| --- | --- | --- |
| Streamlit 公网应用 | 未部署 | 当前没有团队提供的 Demo URL，也没有可验证的本项目公网应用。`https://llm-final-project.streamlit.app` 会跳转到 Streamlit 登录页，不能作为公开 Demo 使用。 |
| GitHub Pages | 尚未发布 | `https://utl-cpu.github.io/LLM-Final-Project/` 返回 404。GitHub Pages API 和 deployment 均无已配置或运行记录。展示页 workflow 已存在，发布仍需要仓库 Pages 配置。 |
| 展示二维码 | 未发布 | 已本地构建并解码验证，二维码指向 Pages 展示页的录屏区 `https://utl-cpu.github.io/LLM-Final-Project/#walkthrough`。Pages 尚未发布，且 GitHub 仓库当前为私有，录屏无法作为公开备用入口访问。 |

没有 Streamlit URL 时，部署指南中保留空配置。不要把本机地址、登录页或旧二维码称作公开 Demo。

## 本地功能核验

本次使用 Python 3.11 本地运行 Streamlit，并通过浏览器自动化及项目测试检查：

- Streamlit 健康端点 `/_stcore/health` 返回 `ok`。
- 离线虚构问答展示引用原文及证据不足提示，来源编号查询正常。
- 非离线会话从 FAISS 索引读取 `doc002-p001-c001`，显示 CDC 文件名、物理页码和原文链接。链接目标为 CDC PDF，HTTP 状态为 200。
- 将 CDC 原始 PDF（215,963 字节、2 页）上传到浏览器中的离线演示应用后，显示从原文提取的内容和第 1、2 页页码。PDF 使用真实文件解析流程，摘要模型为离线演示模型。已在本机保存的浏览器验收截图中核对摘要与页码。
- `python -m unittest discover -s tests -v` 通过 77 项测试。

## 尚未完成的真实联调

- 用户尚未提供 Qwen 服务地址、模型名称及 API Key。项目 `.env` 与托管 Secrets 均未配置，尚未完成真实 Qwen 生成测试。
- 按来源编号读取已索引原文及其 CDC 链接已在本地后端和界面分别核验。为测试真实向量检索，已在本地环境安装 `FlagEmbedding==1.4.2` 并尝试加载 BGE-M3；Hugging Face 约 2.27 GB 权重下载停留在 0 字节未完成，检索模型未能加载，真实向量检索和端到端 Qwen + RAG 问答尚未验收。
- PDF 上传与摘要使用真实 PDF 解析流程和离线演示模型。真实 Qwen PDF Summary 尚未验收。

## 配置就绪后的复验

1. 在本地 `.env` 或 Streamlit Secrets 填入 `QWEN_BASE_URL`、`QWEN_MODEL` 和 `QWEN_API_KEY`，不要将密钥提交到 Git。
2. 安装 `requirements.txt` 中的 CPU 检索依赖并确保 `data/index/` 中的 FAISS 索引和元数据可用。
3. 在线检验 Streamlit Demo、Qwen 回答、证据不足处理、来源打开及真实 PDF 摘要。
4. 在 GitHub 仓库 Settings 中启用 Pages 并选择 GitHub Actions，再运行 **Publish project showcase**。输入可访问的 Streamlit Demo URL 后核对页面和二维码目标。

## Git 与 RAG 文件

本验收变更提交在 `feature/deployment-demo` 分支，基于 `origin/phase3b-3c-integration`。对应 PR 为 [#14](https://github.com/UTL-cpu/LLM-Final-Project/pull/14)，等待团队验收。`main`、`phase3b-3c-integration` 未被本次改动。

以下文件本次没有修改：

- `rag/service_v2_final.py`
- `rag/prompts_v2_final.py`
- `rag/retrieval_v2.py`
