# MediAssist AI — Interface Specification

> Version: 1.0 (proposed contract for team approval)  
> 分工更新（V2）：冯梁接管现有模型客户端、Qwen API 与推理服务；学长负责应用部署、PDF 摘要、工具编排与展示。签名及状态协议沿用 v1.0。
> Repository: `UTL-cpu/LLM-Final-Project`  
> Scope: Type 2 Diabetes Patient Education

## 1. 项目范围与模块边界

固定路线：Python + Qwen Instruct + BGE-M3 + FAISS + PyMuPDF + Streamlit。首期使用可访问的 Qwen 服务（API 或本地服务均可），通过同一个模型客户端抽象调用。具体模型 ID、服务端点、依赖版本待双方完成环境验证后记录。推荐 Python 3.10 作为共同环境起点。

| 模块 | 负责人 | 交付 |
|---|---|---|
| `rag/` | 冯梁 | 官方资料预处理、知识库、Embedding、检索、Prompt、问答、引用映射 |
| `evaluation/` | 冯梁 | 测试集、Baseline/RAG 对照实验、指标和失败案例 |
| `app/` | 学长 | Streamlit、应用服务、异常与展示（其中现有 model_client.py 由冯梁接管） |
| `document/` | 学长 | 用户上传 PDF 的独立解析、结构化摘要和引用 |
| `agent/` | 学长 | 可选 Agent/Skill/Tool Calling |
| `shared/`、`docs/`、`tests/` | 共同 | 数据协议、接口变更与联调测试 |

知识库 PDF 与用户上传 PDF 是不同的数据流。上传文件不自动加入公共知识库。基础版本必须完成 RAG 问答、PDF 摘要、可核查引用、证据不足提示、安全边界与对照实验。Agent 等增强功能不阻塞 MVP。

## 2. 项目目录

```text
LLM-Final-Project/
├── app/
│   ├── frontend.py             # Streamlit 入口
│   ├── backend.py              # 任务编排与应用接口
│   └── model_client.py         # Qwen 客户端实现
├── rag/
│   ├── preprocessing.py        # 知识库 PDF 预处理
│   ├── embedding.py
│   ├── retrieval.py
│   ├── prompts.py
│   └── service.py              # RAGService
├── document/
│   └── service.py              # DocumentService
├── agent/                      # 可选
├── shared/
│   └── contracts.py            # 类型与接口协议
├── evaluation/
├── data/                       # 本地资料、索引（不默认提交）
├── tests/
│   ├── fixtures/
│   └── test_contracts.py
├── docs/
│   └── INTERFACE_SPEC.md
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

各 Python 包按需添加 `__init__.py`。以上为目标结构，并非现有实现。基础版采用同一 Python 进程内的函数/服务对象调用，不强制引入 FastAPI、HTTP 微服务或 Agent 框架。日后如果使用独立服务，须保留相同的字段语义。

## 3. 公共数据协议

双方在 `shared/contracts.py` 使用以下 TypedDict/Protocol（也可共同改用等价 Pydantic 类型）。对外返回普通可 JSON 序列化的字典；字段名称和状态值不应自行修改。所有 `page` 为 PDF 物理页序号，从 1 开始，不是印刷页码；`source_url` 无来源链接时为 `None`。耗时统一使用毫秒。所有示例均为虚构测试数据，不构成医学知识。

```python
from typing import Literal, Protocol, TypedDict

Status = Literal['ok', 'insufficient_evidence', 'out_of_scope',
                 'urgent', 'error']

class ErrorInfo(TypedDict):
    code: str
    message: str
    retryable: bool

class Message(TypedDict):
    role: Literal['system', 'user', 'assistant']
    content: str

class GenerationConfig(TypedDict, total=False):
    temperature: float
    max_tokens: int
    timeout_s: float

class GenerationResult(TypedDict):
    status: Literal['ok', 'error']
    text: str
    model: str
    latency_ms: float
    error: ErrorInfo | None

class Evidence(TypedDict):
    source_id: str       # 稳定且唯一的文本块 ID；也是引用 ID
    document_id: str
    document_title: str
    source_organization: str | None
    source_url: str | None
    page: int
    section_title: str | None
    text: str
    score: float | None

class RetrievalResult(TypedDict):
    status: Literal['ok', 'insufficient_evidence', 'error']
    query: str
    evidence: list[Evidence]
    latency_ms: float
    error: ErrorInfo | None

class AnswerResult(TypedDict):
    status: Status
    answer: str
    evidence: list[Evidence]
    citations: list[str]  # source_id；必须属于 evidence
    insufficient_evidence: bool
    latency_ms: float
    error: ErrorInfo | None

class SummaryItem(TypedDict):
    text: str
    pages: list[int]

class SummaryResult(TypedDict):
    status: Literal['ok', 'error']
    document_title: str
    summary: str
    key_points: list[SummaryItem]
    latency_ms: float
    error: ErrorInfo | None

class ModelClient(Protocol):
    def generate(self, messages: list[Message],
                 config: GenerationConfig | None = None) -> GenerationResult: ...
```

`score` 对检索结果为归一化向量的内积（余弦相似度，越高越相关，理论范围 -1 至 1），不是概率；直接查询证据时可为 `None`。BGE-M3 首期只用 dense embeddings，查询和文档均 L2 归一化，FAISS 使用 inner product。不得将相似度当作医学可信度。阈值通过独立验证集选择，并记录配置。`error` 仅在 status 为 `error` 时非空；其他状态为业务结果。`insufficient_evidence` 仅在对应状态时为 true。

## 4. 五个核心接口

### 联调交接单（分工 V2）

| 对接内容 | 应用端需要收到什么 | 联调成功的判据 |
|---|---|---|
| 模型服务 | 可访问的 API 根地址、实际模型 ID、认证方式和一条公开测试消息。凭据通过本地环境或部署平台配置。文档摘要和 RAG 共用同一个 `ModelClient`。 | `generate` 成功返回非空 `text` 和实际模型名；限流或超时返回结构化错误，调用方可读取 `error.code`。 |
| 医学知识库与 RAG | 可导入的 `rag.service.RAGService`、对应版本的索引和元数据、一个有据问题及预期的稳定 `source_id`，另附一个资料未覆盖的问题。 | 用有据问题调用 `answer_question`，取一条引用再调 `get_source_evidence`，文件名、物理页码和原文须与本次证据一致。未覆盖的问题返回空引用及 `insufficient_evidence`。 |
| 应用演示与结果复核 | 从 `app-backend` 使用 Streamlit 和两页虚构示例 PDF。演示人员可从知识问答、证据工具、PDF 摘要三个页面核对结果。 | 检查已引用原文、资料不足提示和摘要第 1、2 页。记录运行模式、应用提交号、实际模型 ID 和索引版本，离线演示单独记录。 |

V2 分工表指定冯梁维护模型客户端和 RAG，学长维护应用和 PDF。上表按交付物组织，方便负责实现、验收或演示的同学各取所需。离线复核命令与在线验收步骤见[联调手册](APP_BACKEND.md)。

### 4.1 `generate(messages, config=None)` — 冯梁维护，学长接入

位置：`app/model_client.py`，实现 `ModelClient` 协议。由应用入口创建实例，并注入 RAGService 和 DocumentService；不在 RAG 内重复实现 Qwen 客户端。

- 输入：消息列表与可选生成配置；模型 ID、服务 URL、认证由客户端环境配置管理。
- 默认建议：temperature=0.1，max_tokens=1024，timeout_s=60；模型能力不支持某参数时应记录并采取兼容处理。
- 输出：`GenerationResult`，`text` 是未经业务解析的模型输出，`model` 为实际模型 ID。失败时 text 为空并返回结构化 error。
- 不在日志、错误消息或源代码中暴露密钥或上传文档全文。
- 可选扩展：`generate_stream(messages, config, cancellation_token=None, on_delta=None)` 仅用于支持流式输出的问答请求。它返回同样的完整 `GenerationResult`；`generate()` 保持原样，PDF 摘要继续使用非流式调用。
- `on_delta` 只用于报告收到模型片段；界面不得把尚未完成引用校验的部分医学回答当作最终答案展示。
- `cancellation_token` 取消时关闭活动 HTTP 响应。客户端会尽快停止等待并断开流；模型服务是否立即终止服务器端计算取决于服务商对断开连接的处理。

### 4.2 `search_medical_knowledge(query, top_k=5)` — 冯梁

位置：`rag/retrieval.py`，由 `RAGService` 暴露同名方法。签名：

```python
def search_medical_knowledge(query: str, top_k: int = 5) -> RetrievalResult: ...
```

- 输入：去除首尾空白后的非空问题，top_k 为 1–20 的整数（默认 5）。
- 输出：按 score 降序的证据，最多 top_k 条；无合适证据时返回 `insufficient_evidence` 与空列表；索引不存在属于 `error`，不能伪装为没有资料。
- 检索阶段不调用 Qwen，不生成医学结论。
- Chunk 在知识库建立时保存唯一 `source_id`（例如 `doc001-p005-c002`）。索引与元数据应对应同一构建版本。

### 4.3 `answer_question(query)` — 冯梁实现，学长接入

位置：`rag/service.py`。建议由 `RAGService` 对象提供方法。

```python
class RAGService:
    def __init__(self, model_client: ModelClient, index_dir: str): ...
    def search_medical_knowledge(self, query: str, top_k: int = 5) -> RetrievalResult: ...
    def answer_question(
        self,
        query: str,
        response_language: str | None = None,
        cancellation_token: CancellationToken | None = None,
        on_delta=None,
    ) -> AnswerResult: ...
    def get_source_evidence(self, source_id: str) -> Evidence | None: ...
```

职责：校验请求 → 安全/范围检查 → 检索 → 判断证据是否充分 → 构造 Prompt → 问答请求优先调用可选的 `model_client.generate_stream()` → 校验完整返回引用 → 生成 `AnswerResult`。未提供流式接口的测试模型仍可使用原 `generate()`。

- Prompt 中使用明确的证据 ID，要求模型输出 JSON：`{"answer":"...","citations":["doc001-p005-c002"],"insufficient_evidence":false}`。
- 代码解析模型 JSON；格式错误可最多重试一次，仍失败则返回 `MODEL_OUTPUT_INVALID`。不将未校验文本作为成功回答。
- 正常医学回答应包含对应引用 ID；引用必须来自本次提供的证据。未知 ID 或缺失引用不得作为正常回答发布。ID 校验不能保证语义支持，需通过人工评估核查。
- 证据不足时给出明确说明，不用模型内部知识补写未证实的医学结论；`citations` 为空。仅分数高不代表证据充分。
- `out_of_scope` 用于超出项目范围或请求诊断/处方等；`urgent` 用于可能的紧急医疗情况，提示及时寻求当地紧急医疗服务。双方共定安全规则，不能完全依赖 Agent。
- 初版单轮问答；不需要持久化聊天历史。用户界面可以展示本次会话，但不擅自改变问答接口。
- Stop 控件仅对知识问答的活动生成任务启用；取消后返回 `GENERATION_CANCELLED`，不把未完成或未校验的模型文本写入聊天记录。
- BGE-M3 查询编码器在同一 Python 进程内共享并在后台预热，避免每个浏览器会话重复加载大型模型；共享 CPU 编码调用串行保护。首次模型加载仍会占用资源，后台预热不能保证每次首次提问都零等待。

返回格式示例（Mock，不是真实医学证据）：

```json
{
  "status": "ok",
  "answer": "示例回答，依据示例资料 [doc001-p005-c002]。",
  "evidence": [{
    "source_id": "doc001-p005-c002",
    "document_id": "doc001",
    "document_title": "Mock Guide.pdf",
    "source_organization": null,
    "source_url": null,
    "page": 5,
    "section_title": null,
    "text": "Synthetic evidence for interface testing only.",
    "score": 0.82
  }],
  "citations": ["doc001-p005-c002"],
  "insufficient_evidence": false,
  "latency_ms": 1200.0,
  "error": null
}
```

### 4.4 `summarize_document(file)` — 学长

位置：`document/service.py`，由 `DocumentService` 暴露。

```python
class DocumentService:
    def __init__(self, model_client: ModelClient): ...
    def summarize_document(self, file: bytes, filename: str = 'uploaded.pdf') -> SummaryResult: ...
```

- Streamlit 使用上传对象的 `.getvalue()` 获得 bytes，传入文件名。模型客户端不直接依赖 Streamlit 对象。
- 初始限制：10 MiB、30 页、文本型 PDF；限制可配置，超限明确拒绝，不静默截断。扫描件 OCR 为可选增强；无法提取文本时提示。
- 解析每页文本，保留物理页号，生成结构化摘要、要点和页码；缺失信息标记“原文未说明”。逐条检查页码是否存在，不制造医嘱或修改药量。
- 首期只允许公开教育资料或虚构文件，界面上传前提示隐私限制。文件按请求临时处理，默认不持久化或加入 FAISS。
- 摘要输入超出模型上下文时采用分批按页总结再合并，或明确提示无法处理；不得假装完整阅读。

Mock 输出：

```json
{
  "status": "ok",
  "document_title": "mock.pdf",
  "summary": "Synthetic summary for UI testing.",
  "key_points": [{"text": "Example point", "pages": [1, 2]}],
  "latency_ms": 980.0,
  "error": null
}
```

### 4.5 `get_source_evidence(source_id)` — 冯梁提供，学长展示

位置：`rag/service.py`。返回与唯一 ID 对应的 `Evidence`；ID 不存在返回 `None`，由调用方显示“未找到来源”。索引读取故障不能当作未找到，应向应用抛出约定的受控错误，由后端转换为 `INDEX_UNAVAILABLE`。不得使用 source_id 作为任意文件路径。

## 5. 运行时组装与调用方向

以下是设计示意，不是已经存在的可运行实现。应用入口负责组装依赖，避免 RAG 与 app 互相导入。

```python
# app/frontend.py or app/backend.py (composition root)
client = QwenClient.from_env()
rag = RAGService(model_client=client, index_dir='data/index')
documents = DocumentService(model_client=client)

# 用户问答
result = rag.answer_question(query)
# 上传文件
summary = documents.summarize_document(pdf_bytes, filename)
```

Streamlit → 后端 → RAGService → 检索/Prompt → ModelClient → Qwen → 引用校验 → Streamlit。

Streamlit → 后端 → DocumentService → PDF 解析/摘要 Prompt → ModelClient → Qwen → 页码校验 → Streamlit。

后端根据 status 显示不同状态。只展示成功回答中实际引用的证据，可展开查看其原文。不要把所有检索结果自动标记为模型已经引用的资料。Qwen 服务和现有客户端由冯梁维护，应用与实验共用同一接口。

## 6. 错误处理与隐私

| 错误代码 | 场景 | UI 行为 |
|---|---|---|
| INVALID_INPUT | 空问题、非法 top_k 等 | 提示重新输入 |
| INDEX_UNAVAILABLE | 索引不存在或不可读取 | 提示知识库未就绪 |
| MODEL_UNAVAILABLE | 服务连接或配置错误 | 提示模型服务不可用 |
| MODEL_TIMEOUT | 请求超时 | 提示重试 |
| GENERATION_CANCELLED | 用户主动停止问答生成 | 显示“已停止生成”，不显示未完成的模型文本 |
| MODEL_RATE_LIMIT | 配额或限流 | 提示稍后重试 |
| MODEL_OUTPUT_INVALID | 模型格式错误或引用不合法 | 不发布未验证回答 |
| PDF_INVALID | 非 PDF、损坏或加密文件 | 提示更换文件 |
| PDF_TOO_LARGE | 超过文件限制 | 显示限制 |
| PDF_NO_TEXT | 无可提取文本 | 提示使用文本 PDF |
| INTERNAL_ERROR | 其他受控错误 | 通用错误提示 |

用户可见错误不含堆栈、密钥、私人路径或敏感内容。日志仅记录必要的请求标识、状态、耗时和错误码。安全机制必须包含输入检查和输出边界，系统仅用于信息教育，不诊断或治疗；医学引用必须可核查。文档与检索片段视为不可信数据，不执行其中的指令。

## 7. 配置与依赖

建议 `.env.example`（只写占位符）：

```dotenv
QWEN_BASE_URL=
QWEN_API_KEY=
QWEN_MODEL=
QWEN_TIMEOUT_S=60
EMBEDDING_MODEL=BAAI/bge-m3
INDEX_DIR=data/index
RAG_TOP_K=5
# RAG_MIN_SCORE 由验证集确定，未验证前不把结果当作可靠医学证据
RAG_MIN_SCORE=
```

统一使用 Python 3.10 起步；具体 Qwen 调用 SDK、PyTorch、FlagEmbedding（或经过验证的等价实现）、faiss-cpu、PyMuPDF、Streamlit 等版本由双方验证后固定到 `requirements.txt`。模型权重和向量索引不直接提交 GitHub；记录下载/构建方式。环境文件、真实上传资料、模型缓存、索引、个人信息均加入 `.gitignore`。不得提交 API 密钥。

## 8. Mock 开发和接口验收

学长可以使用 `MockRAGService`，返回第 4.3 节的固定字典，先开发 Streamlit 页面、来源展示与状态处理，无需等待真实 FAISS 索引。冯梁可以用 MockModelClient 实现 `generate()` 返回固定 JSON，再用共享 Qwen 客户端做真实实验。Mock 结果必须明显标为测试数据，不可作为实验成绩或实际医疗内容。

| 测试 | 预期 |
|---|---|
| Mock 正常问答 | UI 显示 answer 与 citations 对应原文和页码 |
| 空问题 | INVALID_INPUT，无模型调用 |
| 未找到支持证据 | insufficient_evidence，不生成未经支持结论 |
| 索引不可用 | error + INDEX_UNAVAILABLE |
| 模型超时 | error + MODEL_TIMEOUT |
| 模型返回不存在的 ID | MODEL_OUTPUT_INVALID，不发布答案 |
| 超出范围/紧急情况 | 对应状态和明确安全提示 |
| 正常文本 PDF | 摘要及有效物理页号 |
| 损坏/无文字/超限 PDF | 对应错误码 |
| 两个不同上传文件 | 不串用彼此内容，不污染公共索引 |
| 文档包含恶意提示指令 | 不将文档指令当成系统指令 |

先通过独立 Mock 测试，再进行真实模型及索引集成测试。双方至少完成一个端到端问答和一个 PDF 摘要案例后再启动完整评估。Baseline 与 RAG 使用同一基础模型、尽量一致的生成配置和同一固定测试集；Baseline 没有引用时，引用指标标为不适用或单独报告覆盖率，不伪造引文。检索命中率与多证据 Recall@k 应分别定义。最终保存真实结果和失败案例。

## 9. Git 协作与变更规则

- `main`：稳定版及双方认可的共同规范。
- `rag-core`：冯梁开发分支。
- `app-backend`：学长开发分支。
- 各自开发独立目录；公共协议、依赖、配置文件等先沟通再修改。
- 先在 main 提交本规范和 README，双方从最新 main 创建分支。
- Pull Request 中说明改动、运行方式、测试结果、是否影响接口；合并后同步 main。
- 需要改字段、签名、状态或目录时先提出 PR 更新规范，经双方确认再同步实现。不得让各自 AI 随意修改对方模块。
- 接口约定通过后，才将本文件从 proposed 标记为 agreed，并记录变更版本。

## 10. 可选 Agent 增强

基础版本稳定后，可注册 `search_medical_knowledge`、`summarize_document`、`get_source_evidence` 工具，由学长实现参数验证、权限限制、调用次数限制和失败回退。上传文件工具只能访问当前请求授权的文件，不允许模型访问任意路径、执行 shell 或访问真实病历。Agent 不能绕过问答与摘要的安全/引用检查。Skill 与 RAG 本身不更新模型参数；微调另行评估。

## 11. 当前待确认事项

1. 双方批准本 v1.0 接口（尤其由冯梁负责完整 answer_question，学长对接共享 Qwen client 并负责应用编排）。
2. 验证 Qwen 模型 ID、端点和服务权限；明确是否支持所需生成参数。
3. 在实际机器验证 Python/依赖版本、BGE-M3 资源开销和 FAISS 安装。
4. 通过验证集确定检索阈值；明确测试集、资料版本和数据授权。

本规范以此前《MediAssist AI 开发分工与阶段实施计划》为基础，新增字段定义、异常约定、模块组装与测试要求。所有代码签名和 JSON 为开发合同及示例，不表示模块已实现或测试通过。
