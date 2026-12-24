# 知衡 MediAssist AI

**面向慢病管理与患者教育的个人健康 Agent（课程最终项目）**

> 仅用于合成数据的课程演示，不提供诊断、处方、个体化用药或急救替代。未实现账号认证或数据库加密，请勿输入真实身份、病历或上传真实截图。

## Streamlit Community Cloud 部署

在 Deploy an app 的 GitHub URL 一栏粘贴以下地址。

```text
https://github.com/MediAssist-AI/LLM-Final-Project/blob/streamlit-cloud/workspace/streamlit_app.py
```

建议选择 Python 3.11 或 3.12。入口同目录的 `workspace/requirements.txt` 提供 Python 依赖，根目录的 `packages.txt` 安装合成报告所需中文字体。每个访客会话独立使用临时 SQLite 文件并预置合成档案。刷新网页或应用重启会丢失这个会话的更改。

无需密钥即可演示档案、打卡和检索。要使用对话，请在 Advanced settings → Secrets 中配置以下顶层字段。填入自己的密钥，并限制应用访问范围以控制 API 用量。图片识别需要另配支持图片和工具调用的模型。

```toml
QWEN_BASE_URL = "https://api.deepseek.com/v1"
QWEN_MODEL = "deepseek-chat"
QWEN_API_KEY = ""
```

## 启动方式（当前版本）

### 1. Streamlit 健康工作台

Windows 下双击仓库根目录的 `start_streamlit.cmd` 即可运行。建议使用 Python 3.11。首次运行时脚本会按需创建 `.venv` 并安装工作台依赖。也可以在仓库根目录手动执行以下命令。

```bash
python -m pip install -r workspace/requirements.txt
python -m streamlit run workspace/streamlit_app.py --server.address 127.0.0.1
```

打开 <http://127.0.0.1:8501/>，选择 **陈亦然（合成示例）**。如果数据库为空，点 **体验合成档案** 即可在本机添加示例。系统只在缺少示例患者时插入合成记录，保留已有的修改。也可填写昵称创建空白档案，或从门诊截图开始建档。

- 左侧可切换患者、新建会话、查看历史会话。窄屏可在侧栏选择「资料」或「对话」，桌面端默认并排显示。
- 「患者档案」按类别新增、编辑和搜索。诊疗记录支持逐项核对报告和对比同单位、同指标的两次结果。点击数值查看原记录。「今日打卡」可以自定义字段、顺序和隐藏项。
- 「AI 建议」显示已经保存的管理、饮食和运动建议。点引用编号看原文，点「去打卡」补充今天的实际记录。模型提案只有在对话中逐张点击「同意写入」才会保存。
- 「会话记忆」支持检索摘要、打开会话和确认删除。删除会话会清除对应消息和未确认提案，保留已确认的记录。
- 可上传、拖入或点击粘贴区域后按 Ctrl + V 导入 PNG/JPEG，单张不超过 4 MB 和 1600 万像素。首次运行会在 `data/demo/` 补齐合成示例图，生成图片需要微软雅黑或 Noto Sans CJK 等中文字体。

Streamlit 通过 `httpx.WSGITransport` 在进程内调用 `workspace/server.py` 的现有 Flask 路由。仅需启动 Streamlit，表单、SQLite 事务、版本冲突校验、模型工具、医学原文和审批逻辑与原网页共用。显式监听本机回环地址时启用持久化，数据库默认位于 `data/workspace.sqlite3`，可通过环境变量 `MEDIASSIST_DB` 改用其他文件。设置 `MEDIASSIST_SEED=1` 可在本地启动时自动添加合成档案。其他监听地址使用云端临时会话模式。

### 2. 模型配置

手动建档、打卡、查询档案和检查指标对比都可离线使用。对话和图片识别会将相关内容发送给配置的模型，请仅使用合成数据。

将仓库根目录的 `.env.example` 复制为 `.env`，配置 `QWEN_BASE_URL`、`QWEN_MODEL`、`QWEN_API_KEY` 后重启服务。示例文件使用 DeepSeek 的文本接口。图片识别需要支持图像输入及工具调用的模型。未配置兼容接口时，程序沿用本机 ccrouter（`127.0.0.1:3456/v1/messages`）。不要提交或分享密钥。

### 3. 原 Flask 网页

```bash
python -m pip install -r workspace/requirements.txt
python -m workspace.demo --generate data/demo --db data/workspace.sqlite3 --seed
python -m workspace
```

打开 <http://127.0.0.1:8765/>。已有示例数据时可跳过第二条命令。

## 已完成的能力

1. **跨会话结构化档案**：基础档案、诊疗报告（含检验明细）、日常记录经患者确认后持久化到 SQLite；重新打开会话仍可按日期、指标和单位对比，例如两次 HbA1c。
2. **工具化医学检索**：`search` 只返回候选原文的标题、来源与定位信息，`read` 才返回逐字原文及相邻段落；模型生成答案时必须引用本轮已读的 `[docID]`。
3. **Harness 约束**：上下文自动汇总当前患者与最近对话；工具参数由服务端校验；引用和授权卡由后端核验；缺失引用时只允许一次修订，仍不合规则不保存提案。
4. **患者授权写入**：模型的 `profile` / `advice` 写入只能形成待确认提案；患者点击「同意写入」后才写入正式记录，拒绝不会留下脏数据。删除会话不删除已确认的档案与建议。
5. **安全边界**：紧急症状与越权诊断/用药请求走规则拦截；服务只接受本机、同源请求，非 GET 请求要求自定义头；上传图片仅当次识别，不写入数据库。

## 离线回归与演示

```bash
# 全部测试（还需安装早期应用的相关依赖）
python -B -m unittest discover -s tests -v

# 工作台专项（含 Streamlit 交互测试，模拟模型响应）
python -B -m unittest discover -s tests -p "test_workspace*.py" -v
```

`data/demo/` 包含合成病史、设备日报、检验单、出院小结和 `ground_truth.json`；图片与真值由同一组虚构数据生成，不是模型输出。`data/index/pilot_metadata.jsonl` 是 12 篇公开糖尿病教育资料切分出的 70 个片段，当前审核状态为 `pending`，仅作演示检索库，不构成临床验证。

## 目录

```text
workspace/      当前主演示：Flask 服务、Harness、知识库检索、SQLite 存储、表单与工具
  static/       原网页前端及共用的 SVG 图标、配色
  streamlit_app.py  Streamlit 入口，负责患者目录、工作区导航和会话选择
  st_*.py       进程内 API 适配、档案表单、建议、打卡、截图建档和对话
  paste/        Streamlit 图片粘贴组件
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
