# app-backend 联调手册

运行以下命令时，请在 `app-backend` 分支的仓库根目录操作。`main` 上的这份手册供团队查阅。接口字段以[公共规范](INTERFACE_SPEC.md)和 [app-backend 的 Python 类型定义](https://github.com/UTL-cpu/LLM-Final-Project/blob/app-backend/shared/contracts.py)为准。

## 部署端口

| 结构图中的连接 | 通信方式 | 需要配置什么 |
| --- | --- | --- |
| 浏览器 → Streamlit | HTTP / WebSocket，共用一个本机监听端口 | 本分支默认 `127.0.0.1:8501`，启动时可用 `--server.port` 覆盖。 |
| Streamlit → Backend → Medical RAG / Document Assistant | 同一 Python 进程内调用服务对象 | 不分配 TCP 端口。后端按用户选择分发问答或摘要任务。 |
| Medical RAG → BGE-M3 / FAISS，Document Assistant → PyMuPDF | 本地模型、索引文件及 PDF 解析库 | FAISS 索引目录由 `INDEX_DIR` 指定。上传 PDF 按请求处理。 |
| 两条业务流程 → 共享 Qwen 云服务 | 应用向服务商发出的 HTTPS 请求 | 常规 HTTPS 目的端口为 `443`。配置 `QWEN_BASE_URL` 和 `QWEN_MODEL`，按服务要求设置 `QWEN_API_KEY`。 |
| 两条业务流程 → 自建 Qwen 服务（云服务的替代部署） | 应用连接模型服务器已有的 OpenAI 兼容端点 | 使用部署方公布的地址和端口。例如服务监听本机 8000 时可写 `QWEN_BASE_URL=http://127.0.0.1:8000/v1`。应用不会启动模型服务器。 |

因此，采用云 Qwen 时应用机器只需监听 Streamlit 的一个端口。更换前端端口不影响模型地址。可选 Agent 以后也可以作为后端的进程内模块，独立服务化时再约定监听地址和鉴权。

## 五个交接接口

所有业务结果均为可 JSON 序列化的字典。物理页码从 1 起计，耗时字段 `latency_ms` 使用毫秒。只有 `status="error"` 才携带非空的 `error={code,message,retryable}`。

| 调用方 → 提供方 | Python 接口 | 联调约定 |
| --- | --- | --- |
| RAG、Document → 冯梁维护的共享 Qwen 客户端 | `generate(messages, config=None) -> GenerationResult` | 接受 `system/user/assistant` 文本消息。默认温度 0.1、最大输出 1024 tokens、60 秒超时。返回原始 `text`、`model` 与结构化状态，交由业务模块解析。 |
| Backend / RAG → rag-core | `search_medical_knowledge(query, top_k=5) -> RetrievalResult` | 非空查询，`top_k` 为 1–20。真实检索由 rag-core 提供，证据按相似度降序。空结果与索引故障分别走 `insufficient_evidence` 和 `INDEX_UNAVAILABLE`。 |
| UI → Backend → rag-core | `answer_question(query) -> AnswerResult` | 单轮输入。rag-core 负责检索、提示词、证据及医学边界判断。应用按状态展示，只展开 `citations` 实际引用的 `evidence`，成功答复含未知或缺失引用时返回 `MODEL_OUTPUT_INVALID`。 |
| UI → Backend → Document | `summarize_document(file: bytes, filename="uploaded.pdf") -> SummaryResult` | 调用方传 `uploaded_file.getvalue()`。默认最多 10 MiB、30 页，接受有文字层的 PDF。输出 `document_title`、`summary`、`key_points=[{"text": ..., "pages": [1]}]`。逐批校验页码，失败时不展示部分摘要。 |
| UI → Backend → rag-core | `get_source_evidence(source_id) -> Evidence 或 None` | 输入建库时生成的稳定片段 ID。命中返回文件名、物理页号和原文；未知 ID 显示“未找到来源”，索引不可读显示 `INDEX_UNAVAILABLE`。 |

`rag-core` 实现真实的三项 RAG 接口。本分支提供相同签名的显式 Mock 来联调引用显示。队友的 `rag.service.RAGService` 可导入后，应用入口以 `RAGService(model_client=client, index_dir=...)` 组装真实服务，并把同一个 `client` 注入 `DocumentService`。共享的 `ModelClient` 仅要求 `generate`，使用这些接口无需供应商支持函数调用。

## Qwen 接入与配置

客户端向 `{QWEN_BASE_URL}/chat/completions` 发起 `POST`，请求体包含 `model`、`messages`、`temperature`、`max_tokens`。配置密钥时发送 `Authorization: Bearer …`。端点如需 `/v1` 前缀，应把它写进根地址。程序从响应的 `choices[0].message.content` 取文本，分别报告限流、超时、服务不可用及输出无效。

| 配置项 | 本分支读法 |
| --- | --- |
| `QWEN_BASE_URL`、`QWEN_MODEL` | 部署方提供的根地址和实际模型 ID。模板预留空值。 |
| `QWEN_API_KEY` | 模型服务需要认证时填写。 |
| `QWEN_TIMEOUT_S` | 默认 60 秒。调用方可用 `config["timeout_s"]` 覆盖。 |
| `INDEX_DIR` | 传给真实 RAG 服务，默认为 `data/index`。 |

进程环境变量优先于项目根目录的 `.env`。BGE-M3、检索阈值和索引构建配置由 rag-core 维护。模型服务可以接收到用户问题、检索片段或分批发送的 PDF 正文，演示资料限公开或虚构内容。

## 本地复核

从仓库根目录安装应用依赖。以下命令适用于 Windows PowerShell，本分支在 Python 3.11 上验证。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m streamlit run app/frontend.py
```

- **离线问答联调**　开启侧栏「离线演示」，输入“示例资料的主题是什么？”，核对 `demo-p001-c001`、第 1 页和对应原文。其他问题返回证据不足。Mock 使用虚构文本，仅验证接口。
- **真实问答联调**　关闭 Mock，准备队友的 `rag.service`、对应索引和模型配置。索引或模块缺失会显示知识库未就绪。
- **文档联调**　上传一份公开或虚构的文字型 PDF，验证要点的页码能回到原文。在线模式调用共享模型，离线演示模式按真实页码摘录。
- **端口冲突**　如 8501 正在运行其他应用，在上述启动命令末尾添加 `--server.port 8502`，打开 `http://127.0.0.1:8502`。

## 两端如何独立验收

**模型端先验连接。** 从仓库根目录运行下列脚本。请在本机环境或根目录 `.env` 填入模型配置。脚本只打印状态、模型名、耗时及错误码。

```python
from dotenv import load_dotenv
from app.model_client import QwenClient

load_dotenv(".env", override=False)
reply = QwenClient.from_env().generate([{"role": "user", "content": "只回复 OK"}])
print(reply["status"], reply["model"], reply["latency_ms"], (reply["error"] or {}).get("code"))
```

**RAG 端再验来源。** 在集成环境运行下面的 Python 代码，输入随该版索引提供的有据问题。通过后再输入一个资料未覆盖的问题，预期 `status == "insufficient_evidence"`、`citations == []`。若先看到 `INDEX_UNAVAILABLE`，请检查 RAG 包、`INDEX_DIR` 和元数据版本。

```python
from app.backend import build_backend, cited_evidence

backend = build_backend(mock_rag=False)
answer = backend.answer_question(input("有据问题："))
assert answer["status"] == "ok", (answer["status"], answer["error"])
for item in cited_evidence(answer):
    source = backend.get_source_evidence(item["source_id"])
    assert source and all(source[k] == item[k] for k in ("document_id", "page", "text"))
missing = backend.answer_question(input("资料未覆盖的问题："))
assert missing["status"] == "insufficient_evidence" and missing["citations"] == []
```

**应用与演示端可先离线验收。** 打开 `http://127.0.0.1:8501/?demo=1`，点击示例问题后，在「证据工具」查询 `demo-p001-c001`；在「PDF 摘要」使用两页示例，核对两个物理页号。切换到在线模式后用同一份公开或虚构 PDF 验收真实模型输出。在线须记录模型 ID、索引版本和实际结果，离线测试仅核对交互与数据契约。

展示页、二维码、备用录屏与部署步骤见 `app-backend` 分支的 `docs/DEPLOYMENT.md`。

## 模型渠道与 9B 部署

模型访问统一走 OpenAI 兼容接口（`QWEN_BASE_URL` / `QWEN_MODEL` / `QWEN_API_KEY`），
两条渠道（DeepSeek API 已实测；自建 9B 待部署）：

| 渠道 | `QWEN_BASE_URL` | `QWEN_MODEL` | 备注 |
| --- | --- | --- | --- |
| DeepSeek 官方 API（联调） | `https://api.deepseek.com/v1` | `deepseek-chat` | 控制台 `https://platform.deepseek.com/`，接口域名是 `api.deepseek.com` |
| 服务器自建 9B | `http://<服务器IP>:8000/v1` | `MediAssist-9B` | 权重与完整步骤见 `proj/models/README.md` |

两条渠道对应用代码完全透明，切换只改环境变量。自建渠道下推理、检索、存储全部在部署机器内，
患者资料不外发；走官方 API 时档案存储仍在本地，但问答请求文本会发给服务商。
