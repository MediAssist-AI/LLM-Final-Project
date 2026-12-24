# 知衡工作台（workspace）技术说明

`workspace/` 是当前主演示：一个只监听本机的 Flask + SQLite 应用，把
**多轮医学证据获取、跨会话结构化健康记忆、患者授权写入与 Harness 护栏**
放进同一个对话界面。它面向合成数据的课程演示，不是临床产品。

## 快速运行

```bash
python -m pip install -r workspace/requirements.txt
python -m workspace.demo --generate data/demo --db data/workspace.sqlite3 --seed
python -m workspace
# 浏览器打开 http://127.0.0.1:8765/，选择“陈亦然（合成示例）”
```

手动建档、填表、检索浏览与趋势比较不依赖模型。截图预填和对话需要本机
ccrouter 在 `127.0.0.1:3456/v1/messages` 提供 Anthropic Messages 兼容接口。

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `MEDIASSIST_DB` | `data/workspace.sqlite3` | SQLite 文件路径 |
| `MEDIASSIST_MODEL` | `MiniMax-M3.1-Flash` | 对话与截图书转录使用的模型名 |
| `MEDIASSIST_ROUTER_TOKEN` | 空 | 可选，转发给路由的 Bearer token |
| `MEDIASSIST_SEED` | 未设置 | 设为 `1` 且使用默认库时自动补种合成示例 |

本机路由不等于离线推理；上游可用性与留存策略取决于路由配置。

## 模块地图

| 文件 | 行数量级 | 职责 |
|---|---:|---|
| `server.py` | 270 | Flask 路由、Host/同源/请求头/CSP 校验、SQLite 请求级事务、建档、审批、发送消息 |
| `harness.py` | 294 | 上下文组装、规则分流、同步模型循环、至多一次修复、引用/授权卡复核、报告图片转录 |
| `tools.py` | 249 | 注册 `search / read / profile / advice`；参数校验、已读集合、来源检查与安全 guard |
| `knowledge.py` | 151 | 词法 IDF + 概念映射检索；`search` 只给定位，`read` 返回原文与前后邻段 |
| `store.py` | 233 | 表结构、版本哈希、提案 `decide` 事务、来源快照、会话删除 |
| `forms.py` | 379 | 字段目录、条件表单、数值/日期校验、同指标同单位日期比较 |
| `demo.py` + `static/` | 248 + 前端 | 合成患者与病历图、示例数据、三页工作台前端 |

## 三条机制

### 1. 证据循环（search → read → answer）

1. 模型先 `search`，只拿到候选的 `id/title/page/organization/matches`；
   候选 `id` 进入本轮 `allowed` 集合。
2. `read` 才返回逐字原文，并只接受本轮 `allowed` 的段落；读完后把
   `previous/next` 邻段加入 `allowed`。新会话直接 `read` 某个 ID 会被拒绝。
3. 回答与建议卡中的 `[docID]` 必须来自本轮实际 `read` 的原文；未读引用、
   伪造 ID 或应引未引都会触发后端复核问题。

试点索引来自 `data/index/pilot_metadata.jsonl`：12 篇公开糖尿病教育资料
切分的 70 个片段，全部 `review_status=pending`，只作演示检索库。

### 2. 跨会话结构化记忆

- 档案、诊疗记录（含 `observations` 检验明细）与日常记录在患者确认后写入
  SQLite；图片只在当次识别时送入模型，不落库。
- 对话上下文每轮只带当前患者三组资料的**版本哈希与摘要**、其他会话压缩
  记忆（最多 6 个）、本会话最近消息与最近压缩问答；旧工具调用与图片不重放。
- 同指标、同单位、不同采集日期的最近两次记录可比较，例如 3 月 HbA1c 8.1%
  与 6 月 7.2%，差值为 −0.9 个百分点（百分比差用百分点）。
- 删除会话会删除消息与未处理的提案，但不删除已确认的档案、建议与记录。

### 3. 患者授权写入

- 模型的 `profile write` / `advice write` 只把草稿 append 到本轮
  `tools.drafts`，返回 `{"status": "pending_user_approval", "saved": false}`；
  工具本身没有数据库句柄。
- 服务端把提案存为 `proposals`（`status=pending`），前端展示待确认卡；
  只有患者调用 `POST /api/profiles/<pid>/proposals/<id>` 选择 `approve`
  后，`store.decide()` 才在事务中写入正式记录；选择 `reject` 不留数据。
- 模型不得声称“已保存”；没有提案却声称写入会被 `check_answer` 拦截。

## Harness 与安全边界

一次对话是有上限的同步循环：组装上下文 → 规则分流（`URGENT` /
`OUT_OF_SCOPE` 在调用模型前直接返回）→ 模型返回 `tool_use` → 服务端按白名单
与 schema 校验参数并执行 → 返回 `tool_result` → 模型继续或给最终回答 →
复核引用、建议卡与授权声明。

- 上限：最多 13 轮；单轮超过 16 次调用或工具事件超过 30 即中断；总时限
  150 秒；每轮模型调用受剩余时间约束。
- 复核不通过时只允许修复一次（附具体问题让模型改写），二次仍失败返回
  “未能核实出处或生成有效授权卡，本轮未保存提案”。
- 需要个人健康方案时必须三张 `advice` 卡（管理/饮食/运动）齐全、每张带
  本轮已读出处；足部症状场景分别校验足部与运动两类来源，并拦截病因推定、
  训练量与替代运动等越权断言。
- HTTP 层：只接受 `127.0.0.1` / `localhost` 的 Host；拒绝 `Sec-Fetch-Site:
  cross-site`；非 GET/HEAD 必须带 `X-MediAssist: 1`；响应设置
  `Cache-Control: no-store`、`Referrer-Policy: no-referrer`、
  `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY` 与 CSP。
- 上传图片：仅接受 PNG/JPEG，原始 ≤4 MB、≤1600 万像素；经 EXIF 旋转、
  RGB 转换、最长边缩到 1800px、JPEG 90 后当次送模型，不写入 SQLite。
- 已知边界：只监听本机；无账号隔离、无数据库加密、无备份/审计；只适用于
  合成数据，不能直接用于真实患者或真实身份信息。

## HTTP 接口概览

| 方法与路径 | 说明 |
|---|---|
| `GET /` | 工作台页面与静态资源 |
| `GET/POST /api/profiles` | 列出 / 新建患者档案 |
| `POST /api/intake/extract`、`POST /api/intake` | 病历截图字段转录 / 确认建档 |
| `GET/PATCH /api/profiles/<pid>` | 读取档案、偏好与建议 |
| `POST /api/profiles/<pid>/records/extract`、`/records` | 记录图片转录 / 写入记录 |
| `POST /api/profiles/<pid>/sessions`、`/chat` | 新建会话 / 发送消息 |
| `POST /api/profiles/<pid>/proposals/<id>` | 患者审批（approve / reject） |

所有非 GET 请求需带 `X-MediAssist: 1` 并发送 JSON；具体字段见
`docs/INTERFACE_SPEC.md` 与 `shared/` 下的数据契约。

## 离线测试

```bash
python -B -m unittest discover -s tests -v                 # 106 项
python -B -m unittest discover -s tests -p "test_workspace*.py" -v  # 39 项
```

`tests/test_workspace.py`（31）、`test_workspace_demo.py`（3）与
`test_workspace_knowledge.py`（5）覆盖建档、提案审批、跨会话比较、工具权限、
引用校验、安全规则、删除会话后的档案保留等行为。测试通过只说明软件行为
符合断言，不等于临床有效。

## 已实现 与 未执行

**已实现并已本地验证**：三页工作台、手动建档/表单/比较、截图预填（依赖
ccrouter）、证据检索与引用校验、跨会话记忆、患者授权写入、Harness 规则与
HTTP 防护、106 项离线测试。

**未执行、不宣称**：4B 后训练（方案与预算见《训练方案正式版》，尚未在 GPU
启动）、临床或真实用户研究、知识库医学审核、账号隔离/加密部署、真实模型
质量评测。
