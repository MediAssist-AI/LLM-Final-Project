# 知衡 MediAssist AI

**面向慢病管理与患者教育的个人健康 Agent（课程最终项目）**

> 仅用于合成数据的课程演示，不提供诊断、处方、个体化用药或急救替代。本演示仅监听本机，未实现账号隔离或数据库加密，请勿输入真实身份、病历或上传真实截图。

## 启动方式（当前版本）

### 1. 正式版：Flask 三栏工作台（演示与提交用）

```bash
python -m pip install -r workspace/requirements.txt
cp .env.example .env          # 填入 QWEN_API_KEY；.env 不入库
python -m workspace.demo --generate data/demo --db data/workspace.sqlite3 --seed
python -m workspace
```

打开 <http://127.0.0.1:8765/>，在进入页选择 **陈亦然（合成示例）**。只需空白工作台时可跳过第三条命令；`--seed` 仅插入尚未存在的保留示例，不覆盖已编辑档案。

- **手动建档/填表/检索**：不依赖模型，可离线使用。
- **截图预填与对话**：默认走 OpenAI 兼容渠道（`workspace/openai_api.py`），读取仓库根目录 `.env` 的
  `QWEN_BASE_URL` / `QWEN_MODEL` / `QWEN_API_KEY`；`.env.example` 已填好 DeepSeek 官方 API
  （`https://api.deepseek.com/v1`、`deepseek-chat`）。未配置时回退到本机 ccrouter
  `127.0.0.1:3456/v1/messages`（Anthropic Messages）；也可用 `MEDIASSIST_PROVIDER=ccrouter` 强制指定。
- DeepSeek 官方 API 当前模型不支持图片输入：截图书转录需改用自建 9B / vLLM 渠道，或手动填表。
- 可用 `MEDIASSIST_DB` 指定其他 SQLite 文件。

### 2. Streamlit 入口（可选，同一工作台）

**线上地址（Streamlit Community Cloud）**：<https://appapppy-jht7ez5lswralkmcyeeuyw.streamlit.app/>

本地启动：

```bash
python -m streamlit run workspace/streamlit_app.py --server.port 8501
```

打开 <http://127.0.0.1:8501/>。它与正式版共用同一个 SQLite 数据库、`store / forms / harness / knowledge`
与同一套审批/引用逻辑；界面目前是按正式版重写的简化版，**视觉与交互尚未与 `workspace/static` 对齐**，
演示仍以第 1 种的 Flask 前端为准。

## 已完成的能力

1. **跨会话结构化档案**：基础档案、诊疗报告（含检验明细）、日常记录经患者确认后持久化到 SQLite；重新打开会话仍可按日期、指标和单位对比，例如两次 HbA1c。
2. **工具化医学检索**：`search` 只返回候选原文的标题、来源与定位信息，`read` 才返回逐字原文及相邻段落；模型生成答案时必须引用本轮已读的 `[docID]`。
3. **Harness 约束**：上下文自动汇总当前患者与最近对话；工具参数由服务端校验；引用和授权卡由后端核验；缺失引用时只允许一次修订，仍不合规则不保存提案。
4. **患者授权写入**：模型的 `profile` / `advice` 写入只能形成待确认提案；患者点击「同意写入」后才写入正式记录，拒绝不会留下脏数据。删除会话不删除已确认的档案与建议。
5. **安全边界**：紧急症状与越权诊断/用药请求走规则拦截；服务只接受本机、同源请求，非 GET 请求要求自定义头；上传图片仅当次识别，不写入数据库。

## 离线回归与演示

```bash
# 全部测试（当前 106 项）
python -B -m unittest discover -s tests -v

# 工作台专项（当前 39 项）
python -B -m unittest discover -s tests -p "test_workspace*.py" -v
```

`data/demo/` 包含合成病史、设备日报、检验单、出院小结和 `ground_truth.json`；图片与真值由同一组虚构数据生成，不是模型输出。`data/index/pilot_metadata.jsonl` 是 12 篇公开糖尿病教育资料切分出的 70 个片段，当前审核状态为 `pending`，仅作演示检索库，不构成临床验证。

## 目录

```text
workspace/      当前主演示：Flask 服务、Harness、知识库检索、SQLite 存储、表单与工具
  static/       正式版前端（index.html + app.js + forms.js + intake.js + style.css）
  streamlit_app.py  Streamlit 入口（同一逻辑的简化界面，待与 static 对齐）
  openai_api.py OpenAI 兼容模型渠道（DeepSeek API / 自建 9B vLLM）
tests/          单元测试与集成测试
data/           合成演示素材与试点索引（运行时 SQLite 可重新生成）
docs/           接口、后端与部署说明；docs/WORKSPACE.md 为工作台技术说明
app/ rag/       早期 Streamlit + RAG/PDF 摘要路线，保留用于对照（非当前版本）
evaluation/     检索评测与 PDF 摘要辅助测试
shared/         数据契约、取消控制与安全规则
third_party/    第三方素材说明与被许可使用的文件
```

## 100M 后训练方案（规划，尚未在 GPU 上执行）

学生起点为 `MedSearch-R1-9B`，教师为 `Qwen3.5-122B-A10B`：80M 完整搜索轨迹做全参数 SFT，20M 可验证任务做 GRPO（50 步门控，300 步上限）。方案、预算与验收判据见提交包内的《训练方案正式版》，不在本仓库运行。

## 早期 Streamlit 路线（非当前版本，仅作对照）

```bash
python -m pip install -r requirements.txt
python -m streamlit run app/frontend.py
```

监听 `127.0.0.1:8501`，加 `/?demo=1` 可查看离线合成问答与带页码的 PDF 摘录。这是旧版 RAG/PDF 摘要界面，
不代表当前正式版；当前版本的启动方式见上方「启动方式」。旧路线说明见 `docs/APP_BACKEND.md`。
