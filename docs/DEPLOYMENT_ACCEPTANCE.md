# 部署与功能验收总结报告

## 在线演示修复复测

本次以集成提交 6de009c 为基线。展示分支修复了模拟停止、对话标题预填、PDF 说明与小文件大小显示。Windows 本机使用云端入口和独立 Python 3.11 环境，83 项测试通过。浏览器复测包含下列场景。

- 普通问题即时返回。模拟慢速问答可以中途停止，之后可再次提问。若不停止，约 15 秒后返回带引用的示例答案。
- 侧栏自动命名和手动改名后，编辑框预填已保存的名称。简体中文空白对话显示「新建对话」。
- 上传两页示例显示 1.9 KiB。中文结果保留物理页码、原文和离线说明。对于部分无文字页的文件，单元测试另核对了缺失页码的传递。

[演示流程与新截图](DEMO_RUNBOOK.md)提供复现步骤。[线上应用](https://appapppy-qcadpt8taedhjakvxnc66u.streamlit.app/)的 GitHub 源码入口指向本功能分支。发布后需以线上按钮和实际交互验证托管版本。本次未调用真实模型。

## 2026 年 12 月 18 日复验（历史）

共同基线为远端 `phase3b-3c-integration` 的 `c0e9cf5`。继续使用已经从该基线建立的 `feature/deployment-demo`，在独立 Git 工作树内操作。未更新 `main` 或 `phase3b-3c-integration`。

### 独立环境与检查结果

在 Windows 上新建 Python 3.11.9 虚拟环境，从 `cloud/requirements.txt` 安装 Streamlit 1.58.0、PyMuPDF 1.28.2 和 python-dotenv 1.2.4。使用 Playwright 1.66.0 与本机 Edge 运行浏览器验收。依赖检查、编译检查及 78 项离线测试通过。

| 功能 | 验收结果 |
| --- | --- |
| 启动与 Streamlit 交互 | 健康端点返回 `ok`。普通 URL 直接进入展示模式，不需要查询参数或模型密钥。 |
| Knowledge Q&A | 内置问题返回虚构引用 `demo-p001-c001` 和第 1 页原文。资料未覆盖的问题显示证据不足。 |
| Evidence Tools | 按 ID 和按示例问题均命中来源。未知 ID 显示未找到，空查询显示 `INVALID_INPUT`。修复了英文界面把工具错误显示成无结果的问题。 |
| Chat History | 可新建、切换、重命名和删除对话。历史保存在当前会话。 |
| PDF Summary | 内置两页样例以及下载后重新上传的文件均显示第 1、2 页。替换文件清除旧摘要，无效 PDF 显示 `PDF_INVALID`，26 MiB 文件在展示入口被拒绝。 |
| Stop Generation | 使用本机可取消的等待替身，确认停止按钮可用、取消后不发布部分答案、后续问答正常。同时新增单测，确认关闭 HTTP 响应的回调受阻时，UI 发起取消仍会立即返回。 |
| 演示材料 | [四分钟流程及素材](DEMO_RUNBOOK.md) 包括本地和在线方案、两页样例、五张浏览器截图与原有短录屏。 |

本轮未调用真实 Qwen 或 BGE-M3。浏览器验收验证的是展示逻辑、PDF 文本解析和客户端取消行为。真实流式服务关闭时间及服务端是否停止计算仍需按实际服务复核。

### 当前未完成的验证

- Community Cloud 入口和依赖已在功能分支准备。需要在平台完成实际部署，并从评审账号核验最终 URL。本地验收通过无法确认云端已发布。
- 真模型联调缺正式服务配置。获得服务后填写 `QWEN_BASE_URL`、`QWEN_MODEL` 和按需的 `QWEN_API_KEY`，在完整环境重测检索、问答、拒答、引用和 PDF 摘要。
- 纯离线预检 `python -m evaluation.run_phase3c --check` 退出 2，因为本分支缺少冻结输入 `data/processed/retrieval_depth_comparison.json`。真实评估仍需团队补齐冻结输入。
- GitHub 仓库现为公开。早期记录中提到的私有仓库是历史状态。Pages 与二维码应在正式入口可访问后再核验。

## 2026 年 12 月 14 日历史验收

### 公网部署

| 项目 | 状态 | 核验结果 |
| --- | --- | --- |
| Streamlit 公网应用 | 未部署 | 当前没有团队提供的 Demo URL，也没有可验证的本项目公网应用。`https://llm-final-project.streamlit.app` 会跳转到 Streamlit 登录页，不能作为公开 Demo 使用。 |
| GitHub Pages | 尚未发布 | `https://utl-cpu.github.io/LLM-Final-Project/` 返回 404。GitHub Pages API 和 deployment 均无已配置或运行记录。展示页 workflow 已存在，发布仍需要仓库 Pages 配置。 |
| 展示二维码 | 未发布 | 已本地构建并解码验证，二维码指向 Pages 展示页的录屏区 `https://utl-cpu.github.io/LLM-Final-Project/#walkthrough`。Pages 尚未发布，且 GitHub 仓库当前为私有，录屏无法作为公开备用入口访问。 |

没有 Streamlit URL 时，部署指南中保留空配置。不要把本机地址、登录页或旧二维码称作公开 Demo。

### 本地功能核验

本次使用 Python 3.11 本地运行 Streamlit，并通过浏览器自动化、确定性测试替身及项目测试检查。下面列出的离线界面验收均未调用模型：

- Streamlit 健康端点 `/_stcore/health` 返回 `ok`。
- 离线虚构问答展示引用原文及证据不足提示，来源编号查询和知识库检索工具均正常。
- 历史对话可新建、切换并保留各自问答记录。使用等待型测试替身验证 **Stop** 按钮会取消请求、显示停止状态并移除按钮。
- 非离线会话从 FAISS 索引读取 `doc002-p001-c001`，显示 CDC 文件名、物理页码和原文链接。链接目标为 CDC PDF，HTTP 状态为 200。
- 将 CDC 原始 PDF（215,963 字节、2 页）上传到浏览器中的离线演示应用后，显示从原文提取的内容和第 1、2 页页码。PDF 使用真实文件解析流程，摘要模型为离线演示模型。已在本机保存的浏览器验收截图中核对摘要与页码。
- `python -m unittest discover -s tests -v` 通过 77 项测试。

### 模型联调状态

- 当前 Qwen 服务地址、模型名称及 API Key 为空，尚未执行 Qwen 生成或真实 PDF Summary 请求。
- 一次隔离的本地 BGE-M3 检索验证已成功加载模型并查询真实 FAISS 索引。问题 “What physical activity does the CDC recommend for people with diabetes?” 返回 CDC 原文片段，Top-1 为 `doc002-p001-c002`，第 1 页，分数 0.6933，来源 URL 为 CDC PDF。该次检索约 465 ms。
- 标准 Streamlit 实时检索链路尚未通过验收。在浏览器中测试真实知识库检索时，应用显示 `MODEL_UNAVAILABLE`。因此，Qwen 与实时 RAG 的完整串联、Qwen 回答引用及实时 UI 下的 BGE 初始化仍待验证。
- PDF 上传与摘要通过真实 PDF 解析流程和离线演示模型验证。真实 Qwen PDF Summary 尚未验证。

### 后续模型验证清单

模型和部署配置就绪后，再按以下步骤开展线上验证：

1. 配置 `QWEN_BASE_URL`、`QWEN_MODEL` 和所需的 `QWEN_API_KEY`，确认密钥不会进入 Git。
2. 确认 Streamlit 环境可加载 `FlagEmbedding==1.4.2`、BGE-M3 权重以及 `data/index/` 中的索引与元数据。
3. 在非离线 Streamlit 页面分别验证知识检索、Qwen 有据回答、证据不足拒答、引用编号与原文链接。
4. 上传 CDC PDF 并调用真实 Qwen，核对摘要内容、页码对应关系和错误状态。
5. 配置托管平台及公开 Demo URL 后，复验公网访问、Pages 展示页和二维码目标。

### 配置就绪后的复验

1. 按照上面的模型验证清单补齐 Qwen 配置和标准 Streamlit 检索验收。
2. 在 GitHub 仓库 Settings 中启用 Pages 并选择 GitHub Actions，再运行 **Publish project showcase**。输入可访问的 Streamlit Demo URL 后核对页面和二维码目标。

### Git 与 RAG 文件

本验收变更提交在 `feature/deployment-demo` 分支，基于 `origin/phase3b-3c-integration`。对应 PR 为 [#14](https://github.com/UTL-cpu/LLM-Final-Project/pull/14)，等待团队验收。`main`、`phase3b-3c-integration` 未被本次改动。

以下文件本次没有修改：

- `rag/service_v2_final.py`
- `rag/prompts_v2_final.py`
- `rag/retrieval_v2.py`
