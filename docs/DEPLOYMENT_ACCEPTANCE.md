# 部署与功能验收总结报告

核验日期：2026-12-14

## 公网部署

| 项目 | 状态 | 核验结果 |
| --- | --- | --- |
| Streamlit 公网应用 | 未部署 | 当前没有团队提供的 Demo URL，也没有可验证的本项目公网应用。`https://llm-final-project.streamlit.app` 会跳转到 Streamlit 登录页，不能作为公开 Demo 使用。 |
| GitHub Pages | 尚未发布 | `https://utl-cpu.github.io/LLM-Final-Project/` 返回 404。GitHub Pages API 和 deployment 均无已配置或运行记录。展示页 workflow 已存在，发布仍需要仓库 Pages 配置。 |
| 展示二维码 | 未发布 | 已本地构建并解码验证，二维码指向 Pages 展示页的录屏区 `https://utl-cpu.github.io/LLM-Final-Project/#walkthrough`。Pages 尚未发布，且 GitHub 仓库当前为私有，录屏无法作为公开备用入口访问。 |

没有 Streamlit URL 时，部署指南中保留空配置。不要把本机地址、登录页或旧二维码称作公开 Demo。

## 本地功能核验

本次使用 Python 3.11 本地运行 Streamlit，并通过浏览器自动化、确定性测试替身及项目测试检查。下面列出的离线界面验收均未调用模型：

- Streamlit 健康端点 `/_stcore/health` 返回 `ok`。
- 离线虚构问答展示引用原文及证据不足提示，来源编号查询和知识库检索工具均正常。
- 历史对话可新建、切换并保留各自问答记录。使用等待型测试替身验证 **Stop** 按钮会取消请求、显示停止状态并移除按钮。
- 非离线会话从 FAISS 索引读取 `doc002-p001-c001`，显示 CDC 文件名、物理页码和原文链接。链接目标为 CDC PDF，HTTP 状态为 200。
- 将 CDC 原始 PDF（215,963 字节、2 页）上传到浏览器中的离线演示应用后，显示从原文提取的内容和第 1、2 页页码。PDF 使用真实文件解析流程，摘要模型为离线演示模型。已在本机保存的浏览器验收截图中核对摘要与页码。
- `python -m unittest discover -s tests -v` 通过 77 项测试。

## 模型联调状态

- 当前 Qwen 服务地址、模型名称及 API Key 为空，尚未执行 Qwen 生成或真实 PDF Summary 请求。
- 一次隔离的本地 BGE-M3 检索验证已成功加载模型并查询真实 FAISS 索引。问题 “What physical activity does the CDC recommend for people with diabetes?” 返回 CDC 原文片段，Top-1 为 `doc002-p001-c002`，第 1 页，分数 0.6933，来源 URL 为 CDC PDF。该次检索约 465 ms。
- 标准 Streamlit 实时检索链路尚未通过验收。在浏览器中测试真实知识库检索时，应用显示 `MODEL_UNAVAILABLE`。因此，Qwen 与实时 RAG 的完整串联、Qwen 回答引用及实时 UI 下的 BGE 初始化仍待验证。
- PDF 上传与摘要通过真实 PDF 解析流程和离线演示模型验证。真实 Qwen PDF Summary 尚未验证。

## 后续模型验证清单

模型和部署配置就绪后，再按以下步骤开展线上验证：

1. 配置 `QWEN_BASE_URL`、`QWEN_MODEL` 和所需的 `QWEN_API_KEY`，确认密钥不会进入 Git。
2. 确认 Streamlit 环境可加载 `FlagEmbedding==1.4.2`、BGE-M3 权重以及 `data/index/` 中的索引与元数据。
3. 在非离线 Streamlit 页面分别验证知识检索、Qwen 有据回答、证据不足拒答、引用编号与原文链接。
4. 上传 CDC PDF 并调用真实 Qwen，核对摘要内容、页码对应关系和错误状态。
5. 配置托管平台及公开 Demo URL 后，复验公网访问、Pages 展示页和二维码目标。

## 配置就绪后的复验

1. 按照上面的模型验证清单补齐 Qwen 配置和标准 Streamlit 检索验收。
2. 在 GitHub 仓库 Settings 中启用 Pages 并选择 GitHub Actions，再运行 **Publish project showcase**。输入可访问的 Streamlit Demo URL 后核对页面和二维码目标。

## Git 与 RAG 文件

本验收变更提交在 `feature/deployment-demo` 分支，基于 `origin/phase3b-3c-integration`。对应 PR 为 [#14](https://github.com/UTL-cpu/LLM-Final-Project/pull/14)，等待团队验收。`main`、`phase3b-3c-integration` 未被本次改动。

以下文件本次没有修改：

- `rag/service_v2_final.py`
- `rag/prompts_v2_final.py`
- `rag/retrieval_v2.py`
