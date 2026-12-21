# MediAssist AI 答辩演示手册

演示目标是在 4 分钟内展示来源可追溯的问答、证据工具、会话管理、PDF 摘要与停止操作。展示使用虚构问答资料，PDF 要点来自文件实际文本。没有调用 Qwen 或 BGE-M3，也没有测量医学准确性。

## 开场前准备

- 打开 [MediAssist AI 在线演示](https://appapppy-qcadpt8taedhjakvxnc66u.streamlit.app/)，或从 `feature/deployment-demo` 启动[本机演示](http://127.0.0.1:8501)。
- 将 [两页演示 PDF](demo/reading-card.pdf) 保存到本机。应用的 PDF 标签页也有下载和内置示例。
- 演示前切换到简体中文，用无痕窗口或评审账号按[云端核对步骤](STREAMLIT_CLOUD.md#部署后核对)复测。确认「知识问答」已出现「模拟慢速回答」（Simulate slow answer）。若线上尚未更新，改用本机演示。

## 4 分钟现场流程

| 时间 | 现场操作 | 指给评审看的结果 |
| --- | --- | --- |
| 0:00–0:55 | 打开「知识问答」，点「运行内置示例（中文）」，展开引用。再问「这份资料提到了每周天气吗？」 | 虚构来源 `demo-p001-c001`、第 1 页及原文。第二个问题显示材料未覆盖。 |
| 0:55–1:35 | 打开「证据工具」，按编号查 `demo-p001-c001`。切换到按问题检索，输入「示例资料的主题是什么？」 | 两种方法均返回同一来源片段。 |
| 1:35–2:05 | 点侧栏「新建对话」，展示空对话。切回刚才的对话，打开「⋯」菜单。 | 原对话保留问答。「对话名称」预填当前标题，可以重命名。历史只保存在本次浏览器会话中。 |
| 2:05–3:15 | 打开「PDF 摘要」，上传 `reading-card.pdf` 并生成摘要，或点击内置两页示例。 | 上传时核对以 KiB 显示的大小。生成后展示中文演示说明、按页摘录和两个物理页码。 |
| 3:15–4:00 | 返回「知识问答」，点「模拟慢速回答」，在 15 秒内点「停止」（Stop），再运行普通内置示例。 | 显示「已停止生成」，不展示未完成文本。普通示例仍可立即回答。模拟等待不调用模型，若不取消，等待结束后会给出带引用的内置示例回答。 |

## 本机启动命令

在仓库根目录按[部署说明](DEPLOYMENT.md)准备 `.venv`。启动以下入口即可演示全部步骤。

```powershell
.\.venv\Scripts\python.exe -m streamlit run cloud/streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

如需复现旧版 Stop 验收流程，可在另一个终端启动备用服务。

```powershell
.\.venv\Scripts\python.exe -m streamlit run scripts/stop_demo.py --server.address 127.0.0.1 --server.port 8502
```

打开[本机备用入口](http://127.0.0.1:8502)，输入 `Stop demonstration` 后点击「停止」。这条指令仅用于本地兼容脚本，Community Cloud 继续使用 `cloud/streamlit_app.py`。

## 断网或站点不可用时

本机依赖已安装时，两个演示入口都可以断网运行。也可直接打开以下素材。现有 [短录屏](../site/walkthrough.mp4) 可补充说明基本工作流，录屏未涵盖聊天历史和 Stop。

| 素材 | 用途 |
| --- | --- |
| [01 问答与引用](demo/01-qa-citation.png) | 展开引用，查看片段和页码 |
| [02 聊天历史](demo/02-chat-history.png) | 显示独立会话和重命名 |
| [03 证据工具](demo/03-evidence-tool.png) | 按 ID 核对来源原文 |
| [04 PDF 摘要](demo/04-pdf-summary.png) | 上传两页样例并核对原文页码 |
| [05 取消生成](demo/05-stop-generation.png) | 查看本机测试替身返回的停止状态 |
| [06 模拟慢速回答](demo/06-simulated-answer.png) | 不调用模型，展示停止按钮和等待提示 |
| [07 中文 PDF 结果](demo/07-zh-pdf.png) | 核对演示说明、两条摘录和物理页码 |
| [08 对话名称](demo/08-title-prefill.png) | 查看首次问答后的标题预填 |
