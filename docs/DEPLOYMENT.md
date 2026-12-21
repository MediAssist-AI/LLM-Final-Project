# MediAssist AI 部署与验收

团队共同开发基线为 `phase3b-3c-integration`。部署和演示变更提交到 `feature/deployment-demo`，通过 PR 对接集成分支。

## 无模型展示

本机及 Streamlit Community Cloud 使用同一入口 `cloud/streamlit_app.py`。问答使用虚构资料，PDF 用 PyMuPDF 提取文本并按物理页摘录。展示无需 Qwen 密钥、BGE-M3 权重或 FAISS。请使用公开或虚构的文本型 PDF，单份最多 25 MiB、30 页。

### 在干净环境启动

从仓库根目录使用 Python 3.11。以下命令适用于 Windows PowerShell。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r cloud/requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m streamlit run cloud/streamlit_app.py --server.address 127.0.0.1
```

打开 [本地入口](http://127.0.0.1:8501)。检查 [健康端点](http://127.0.0.1:8501/_stcore/health) 应返回 `ok`。8501 被占用时选择其他端口，并同步修改浏览器地址。Linux/macOS 可用 `python3.11 -m venv .venv` 创建环境，然后在上述命令中改用 `.venv/bin/python`。

在线托管见 [Streamlit Community Cloud 手册](STREAMLIT_CLOUD.md)。现场用 [答辩演示手册](DEMO_RUNBOOK.md) 操作和备用。公开访问以部署后评审能实际打开为准。

### 可重复的浏览器验收

在上述环境安装开发测试依赖。本机已有 Edge 时，直接指定 `--browser-channel msedge`。其他环境可用 `python -m playwright install chromium` 安装 Chromium，并省略浏览器渠道参数。

```powershell
.\.venv\Scripts\python.exe -m pip install playwright==1.66.0
.\.venv\Scripts\python.exe scripts/smoke_demo.py --browser-channel msedge
```

脚本在本机启动临时测试服务，测试结束后自动关闭。覆盖有据/无据问答、引用、证据查询、会话新建/切换/重命名/删除、PDF 样例及上传、错误提示和 Stop。可用 `--artifacts` 指定目录，保存截图与示例 PDF。

在「知识问答」点「模拟慢速回答」（Simulate slow answer），模拟过程最多持续 15 秒。点「停止」后应显示已停止生成，再点普通内置示例确认可以继续提问。另试一次不取消，等待结束后应返回带引用的示例回答。两种演示均不调用模型。`scripts/stop_demo.py` 保留为[本机备用验收入口](DEMO_RUNBOOK.md#本机启动命令)。

在真实服务中，点击 Stop 后应用发出取消信号，在后台尝试关闭流式响应，并在等待期间显示停止中。已经取消的任务不会发布答案。真实服务何时结束客户端读取受网络状态和客户端超时影响，服务端是否终止计算由提供方决定。Stop 适用于问答，PDF 摘要不受此按钮控制。

聊天记录属于当前 Streamlit 会话，不写入共享数据库。浏览器刷新导致会话重建后，历史记录可能清空。跨会话保存需要另行设计身份认证和隔离存储。

## 真实服务联调

完整依赖位于根目录 `requirements.txt`，先前 CPU 环境使用 Python 3.10.21。真实服务请使用单独环境，避免和上面的轻量演示依赖混用。安装完整依赖后运行：

```sh
python -m pip install -r requirements.txt
python -m streamlit run app/frontend.py --server.address 127.0.0.1
```

普通地址启用已配置的真实服务。开发人员也可打开 [本地预览参数](http://127.0.0.1:8501/?demo=1) 检查旧入口的演示链路。在自托管环境需要反向代理访问时，可改为 `--server.address 0.0.0.0`，由部署平台配置 HTTPS、访问控制和 WebSocket 转发。

| 资源 | 用途 |
| --- | --- |
| `QWEN_BASE_URL` 和 `QWEN_MODEL` | OpenAI 兼容 API 根地址和模型 ID |
| `QWEN_API_KEY` | 服务要求认证时从平台获取，存本机忽略文件或部署平台 Secrets |
| `INDEX_DIR` | 默认为 `data/index`，包含 `pilot_faiss.index` 与 `pilot_metadata.jsonl` |
| BGE-M3 权重 | 真实检索的查询编码器，部署端需准备下载环境或缓存 |

真实问答、真实 PDF 摘要、云端可访问性及 Phase 3C 评估的当前状态见[部署验收记录](DEPLOYMENT_ACCEPTANCE.md)和[后端联调手册](APP_BACKEND.md)。

普通入口的 PDF 服务上限为 1024 MiB、30 页。大文件还需要足够内存和临时磁盘空间。扫描件 OCR 不在当前范围。

## 界面语言和平台菜单

应用支持英文、简体中文、港澳繁体中文、西班牙文、法文、阿拉伯文和俄文。虚构问答资料和引用原文保留中文。Streamlit 自带的 Deploy 菜单和帮助链接由平台维护。

## 展示页、录屏和二维码

备用录屏位于 [site/walkthrough.mp4](../site/walkthrough.mp4)。GitHub Pages 和二维码是可选发布项。先用正式身份验证页面或 Demo URL，再生成二维码。未配置线上地址时，现场可直接播放本地录屏。

```sh
python -m pip install segno==1.6.6
python scripts/build_showcase.py --output _site --page-url http://127.0.0.1:8511 --demo-url http://127.0.0.1:8501
python -m http.server 8511 --bind 127.0.0.1 --directory _site
```

回环地址生成的二维码只用于本机预览。若团队启用 Pages，可选择 GitHub Actions 并运行 `Publish project showcase`。给工作流提供已验收的应用地址，或留空使用页面内的录屏。
