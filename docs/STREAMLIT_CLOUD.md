# MediAssist AI 在线展示部署手册

本入口用于 Streamlit Community Cloud 免费托管。打开应用即可体验内置示例问答、证据工具和 PDF 按页摘录。问答使用虚构资料，PDF 需要有文字层，每份最多 25 MiB、30 页。请选择公开或虚构的文件。真实 Qwen 问答、BGE-M3 检索和模型生成摘要继续单独联调。

[当前在线展示地址](https://appapppy-qcadpt8taedhjakvxnc66u.streamlit.app/)。每次更新后请按下方清单复测，确认线上版本已包含本次改动。

## 在 Community Cloud 创建应用

1. 登录 [Streamlit Community Cloud](https://share.streamlit.io/)，连接有权访问项目的 GitHub 账号。在 **Create app** 中选择从 GitHub 部署现有应用。若仓库不可选，请检查 GitHub 授权是否包含该仓库。
2. 填入下表，点击 **Deploy**。如果之前已创建过应用，确认它读取的是这一分支和入口。

| 字段 | 填写内容 |
| --- | --- |
| Repository | `MediAssist-AI/LLM-Final-Project` |
| Branch | `feature/deployment-demo` |
| Main file path | `cloud/streamlit_app.py` |
| Python version | 在 Advanced settings 选择 `3.11` |
| Secrets | 留空 |
| App URL | 可选可用的应用名，最终以平台生成的 `.streamlit.app` 地址为准 |

使用 GitHub URL 输入框时，直接填写[部署分支的 Python 入口文件链接](https://github.com/MediAssist-AI/LLM-Final-Project/blob/feature/deployment-demo/cloud/streamlit_app.py)。

平台会优先读取和入口同目录的 `cloud/requirements.txt`。展示入口无需安装模型权重或 FAISS，也无需在链接中添加 `?demo=1`。根目录的完整依赖继续供本地开发和真实服务使用。

## 部署后核对

1. 用无痕窗口打开最终链接。若出现登录页，请在应用分享设置中授权老师使用的邮箱，再用受邀身份核对。即使 GitHub 仓库公开，也需要核对 Streamlit 应用的分享权限。
2. 切换至简体中文，点击内置问答示例并展开引用，确认来源编号为 `demo-p001-c001`，页码为 1。输入其他普通问题，确认显示证据不足。
3. 在「证据工具」按编号查 `demo-p001-c001`，再检索「示例资料的主题是什么？」，确认两次都返回同一段第 1 页原文。
4. 在侧栏打开该对话的「⋯」菜单，核对「对话名称」是否预填首个问题。重命名后切走再切回，标题、编辑框和历史记录都应与保存结果一致。
5. 在「PDF 摘要」下载内置两页示例后重新上传。生成前检查文件大小约为 `1.9 KiB`，生成后核对中文演示说明、摘录与第 1、2 页原文页码。
6. 回到「知识问答」，点「模拟慢速回答」（Simulate slow answer），在 15 秒内点「停止」。确认没有半截答案，且普通内置示例仍能正常使用。再次模拟并等待结束，确认返回带引用的示例回答。
7. 若看不到模拟按钮，核对平台实际部署的仓库、分支、入口和构建日志。遇到冷启动时按页面提示唤醒应用。答辩前提前打开一次，并保留现有录屏作为备用。

## 在本地预览同一入口

在仓库根目录用 Python 3.11 的独立环境执行：

```powershell
python -m pip install -r cloud/requirements.txt
python -m streamlit run cloud/streamlit_app.py --server.address 127.0.0.1
```

打开 [http://127.0.0.1:8501](http://127.0.0.1:8501)。若云端构建失败，先通过应用日志核对分支、入口、Python 版本和实际读取的依赖文件。
