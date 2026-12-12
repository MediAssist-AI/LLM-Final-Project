# 应用部署与演示（分工 V2）

## 启动交互应用

从仓库根目录在 Python 3.10 环境运行（已在 Python 3.10.21 CPU 环境验证）：

```sh
python -m pip install -r requirements.txt
python -m streamlit run app/frontend.py
```

普通地址 `http://127.0.0.1:8501` 使用已配置的真实服务。开发人员可额外打开 `http://127.0.0.1:8501/?demo=1` 进入隐藏的离线演示模式；该模式使用虚构问答资料，文档处理仍执行真实 PDF 校验和页面解析，随后按页摘录。离线模式不再作为普通用户的侧栏开关显示。

侧栏提供 **New chat** 和历史对话列表，每条对话可单独删除。聊天记录保存在当前 Streamlit 浏览器会话的 session state 中，不写入共享数据库；会话结束或刷新导致 Streamlit 会话重建后，记录不会保留。若要跨浏览器会话持久保存，必须先增加用户身份认证和按用户隔离的存储，不能让未登录访客共用聊天记录。

知识问答在后台执行模型请求。生成期间，页面上方右侧会显示 **Stop**；点击后会关闭客户端正在读取的流式 HTTP 响应，并显示停止状态。模型服务是否同时终止服务器端计算取决于服务商对客户端断开的处理。为避免发布未校验的医学内容，流式片段只用于显示生成状态，不会作为答案展示；完整 JSON 和引用通过校验后才会写入聊天记录。回答完成后显示总耗时。BGE-M3 查询编码器在同一 Python 进程内共享，并在后台预热，避免每个浏览器会话重复加载模型；首次预热期间仍可能有等待。PDF 摘要流程保持原样，不受此 Stop 控件影响。

| 操作 | 可以核对的结果 |
| --- | --- |
| 点击示例问题，展开「查看引用原文」 | 来源编号、文件名、第 1 页和引用原文 |
| 输入示例以外的问题 | 显示证据不足，不生成补充回答 |
| 提交知识问答并在生成期间点击 **Stop** | 停止当前流式请求，显示“已停止生成”，不保存未完成的模型文本 |
| 在侧栏点击 **New chat** | 新建一条独立对话，原有对话仍保留在当前会话列表 |
| 在侧栏选择历史对话 | 显示该对话自己的问答记录 |
| 点击某条对话旁的删除符号 | 只删除该条对话；删除最后一条时自动创建空白对话 |
| 在「证据工具」用编号查询或按问题检索 | 查到原文，或显示未找到、非法输入、服务不可用等状态 |
| 在「PDF 摘要」下载两页示例并上传，或直接使用内置示例 | 显示文件名、按页要点及原文第 1、2 页；更换文件清除上次摘要 |

## 托管 Streamlit

使用 Streamlit Community Cloud 时选择包含这些改动的仓库分支，入口填 `app/frontend.py`，Python 选 3.10，安装根目录的 `requirements.txt`。该依赖文件包含应用、PDF 处理和 CPU 版 RAG 的直接运行依赖（FlagEmbedding、faiss-cpu、NumPy）；首次运行 BGE-M3 时仍需下载模型权重。把部署方提供的模型配置放在平台 Secrets（顶层的 `QWEN_BASE_URL`、`QWEN_MODEL` 和按需的 `QWEN_API_KEY`）。自托管运行 `python -m streamlit run app/frontend.py --server.address 0.0.0.0 --server.port 8501`，由平台提供 HTTPS 和 WebSocket 转发。部署后检验 `/_stcore/health` 及上述用户流程。隐藏离线演示可通过 `?demo=1` 访问；普通用户界面不显示离线演示切换开关。真实问答需要有效的 Qwen 配置和可用索引。索引文件位于 `data/index/`；请确保部署时这两个文件（`pilot_faiss.index`、`pilot_metadata.jsonl`）可用。

## GitHub Pages、入口和二维码

展示页从 `site/` 构建，包含浏览器实际操作录屏。构建时用同一个目标地址生成入口与二维码。下面的命令预览本机部署，回环地址二维码仅用于本机验收：

```sh
python -m pip install segno==1.6.6
python scripts/build_showcase.py --output _site --page-url http://127.0.0.1:8511 --demo-url http://127.0.0.1:8501/?demo=1
python -m http.server 8511 --bind 127.0.0.1 --directory _site
```

公开发布时，在仓库 Pages 设置中选择 **GitHub Actions**。工作流进入默认分支后，手动运行 **Publish project showcase**，选择包含展示页的分支，填入实际可访问的 HTTPS Demo 地址。工作流只上传生成的静态文件。如果还没有公网应用地址，留空即可用展示页内的实机录屏作入口，二维码指向同一录屏。手机扫码联调需要手机可达的公网或局域网地址。离线时可直接播放 `site/walkthrough.mp4`。

## 所有权与联调边界

冯梁接管已有的 `app/model_client.py`、Qwen 服务选型和配置，并负责 RAG 与评估。学长在 `app/backend.py` 注入客户端与服务，维护交互、PDF 摘要、工具路由和应用部署。工具面板由用户选择检索或来源查询，每次提交执行一个工具；错误沿用原服务状态，用户可修改参数重试或回到问答。此演示不使用模型自主选工具。

## Language support and platform documentation

The Streamlit application interface supports English (default), Simplified Chinese, Hong Kong/Macau Traditional Chinese, Spanish, French, Arabic and Russian. The selected language is applied to interface labels, controlled application errors, RAG response instructions and PDF-summary instructions. The offline fixture intentionally contains fictional Chinese source text; source excerpts remain in their original language.

The project showcase at `site/index.html` has its own language selector for the same seven languages. It translates the project description, walkthrough information, QR/demo labels and this deployment explanation. This is the project-controlled alternative for localized help.

The Streamlit **Deploy** dialog and its built-in **Learn more** links are owned by Streamlit/the hosting provider. Their destination pages are external documentation, so this repository cannot force those third-party pages to use the application's selected language. Do not present those external pages as translated by the app.

## Large PDF uploads

The PDF uploader is configured for up to **1024 MiB (1 GiB) per file** through the repository-level `.streamlit/config.toml` setting `server.maxUploadSize = 1024`. Restart the Streamlit server after changing this setting. The document service independently enforces the same byte limit.

The PDF workflow still accepts text-based PDFs of at most **30 pages**. The page limit is intentionally retained to bound extraction and model-generation work; a 1 GiB upload limit does not mean that scanned PDFs or arbitrarily long documents are supported.

The frontend passes Streamlit's uploaded file object directly to the backend instead of calling `.getvalue()`. The document service copies the file to a temporary directory in 1 MiB chunks, opens it from disk with PyMuPDF, and removes the temporary file when extraction finishes. This avoids an additional full-size Python bytes copy, but Streamlit itself still holds the uploaded file in server memory.

**Deployment capacity warning:** `server.maxUploadSize` controls the Streamlit upload limit; it does not reserve RAM, temporary disk space, or guarantee that a hosting provider accepts a 1 GiB request. Streamlit Community Cloud may run out of app resources on very large uploads. Test with smaller PDFs first, and use a self-hosted deployment with sufficient memory, disk space, and request limits for files approaching 1 GiB.
