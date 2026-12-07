# TechResearch Agent

基于 **LangGraph、Function Calling 与 Agentic RAG** 的技术调研后端。输入研究问题后，Agent 制定计划，按证据缺口选择本地知识库检索或网页搜索与读取，最终生成包含引用和原文快照的 Markdown 报告。

项目同时提供命令行入口、FastAPI 任务 API、SSE 进度推送和 SQLite 历史查询。ResQ 预约系统文档是当前示例知识库；检索模块不依赖该项目的业务代码。

## 功能

- **自主调研**：计划、决策、工具执行和报告生成组成有界 LangGraph 工作流。
- **证据检索**：Qdrant 向量检索为默认方案；本地结果包含来源、章节、Chunk ID 与版本。
- **工程可靠性**：整体超时、调用预算、有界重试、结果缓存、来源限制、停滞终止和失败报告。
- **后端服务**：创建任务、查询状态、获取报告；真实节点/工具 SSE；SQLite 持久化。
- **MCP Demo**：独立 stdio Server/Client，发现并调用现有 `retrieve_local` 工具。
- **可复核评测**：冻结题集，独立 BM25、向量与 RRF 对照；保留失败记录和实际 API usage。

## 架构

```mermaid
flowchart LR
    CLI[CLI] --> Agent[LangGraph Agent]
    HTTP[REST Client] --> API[FastAPI / Pydantic]
    API --> Queue[有界队列 / 单个消费者]
    Queue --> Thread[后台线程]
    Thread --> Agent
    Agent --> Tools[retrieve_local / search / fetch]
    Tools --> Local[本地 RAG / retrieve_local]
    Local --> Qdrant[(Qdrant)]
    Tools --> Provider[模型及网页工具服务]
    Agent --> Provider
    Queue --> DB[(SQLite 任务与报告)]
    Agent --> Events[真实节点与工具事件]
    Events --> SSE[SSE Client]
    MCP[MCP Client / stdio Server] --> Local
```

HTTP 服务复用同步 Agent，通过 `asyncio.to_thread` 执行，不阻塞事件循环。一个消费者最多执行 1 个调研任务，最多等待 8 个；队列满时返回 `503`。原 RAG 内部继续使用可终止的 CPU/数据库工作进程。

## 快速开始

### 1. 安装依赖

环境：Python 3.12、Docker Engine 或已启用 WSL 集成的 Docker Desktop。以下命令在项目根目录执行。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
make install
```

`requirements.txt` 固定直接依赖，`requirements.lock.txt` 保存完整的已验证环境；日常安装使用锁文件。

### 2. 配置模型与网页工具

```bash
cp -n .env.example .env
```

在本地编辑 `.env`，替换三个占位值：

| 配置 | 说明 |
| --- | --- |
| `DEEPSEEK_API_KEY` | 模型及网页工具服务凭据 |
| `DEEPSEEK_BASE_URL` | 服务地址；模型请求使用 `/chat/completions` |
| `DEEPSEEK_MODEL` | 服务支持的模型名称 |

网页工具还要求同一服务实现 `/v1/tools/search` 和 `/v1/tools/fetch`，请求/返回格式见 [tools.py](tools.py)。OpenAI 兼容的聊天协议本身不包含这两个工具接口，配置服务时需要确认其支持情况。已有 `.env` 可继续使用；凭据与本地配置均不进入版本库。

### 3. 启动 Qdrant 并导入知识库

```bash
docker compose up -d
docker compose ps
make ingest
```

默认使用 `qdrant/qdrant:v1.20.0`，仅发布本机 `127.0.0.1:6333`，数据保存在 Compose 命名卷。首次导入会下载 `BAAI/bge-small-zh-v1.5` 到 `.cache/fastembed`；已有同配置缓存时可使用 `HF_HUB_OFFLINE=1 make ingest`。八篇示例文档对应五十个 Chunk；同版本重复 Upsert 使用稳定 ID。

服务就绪后可访问 [Qdrant Dashboard](http://127.0.0.1:6333/dashboard/)。WSL 中若提示 Docker 不可用，先检查 Docker Desktop 是否运行、对应发行版的 WSL 集成是否启用。

### 4. 启动 API

```bash
make serve
```

访问 [Swagger API 文档](http://127.0.0.1:8000/docs)，按 Ctrl+C 正常停止。等价命令：

```bash
HF_HUB_OFFLINE=1 .venv/bin/python -m uvicorn service.api:app \
  --host 127.0.0.1 --port 8000 --workers 1
```

必须使用单个 worker，同一个任务数据库由一个服务实例管理。日常运行不启用 `--reload`。

## REST API 与 SSE

| 方法与路径 | 行为 |
| --- | --- |
| `POST /tasks` | 返回 `202`、任务 ID 与 `Location` 状态地址 |
| `GET /tasks/{task_id}` | 查询问题、状态、UTC 时间与失败原因 |
| `GET /tasks/{task_id}/report` | 获取结束后的报告，失败时可包含部分报告 |
| `GET /tasks/{task_id}/events` | 当前状态快照、随后真实节点/工具进度及终态 |

```bash
curl -sS -X POST http://127.0.0.1:8000/tasks \
  -H 'Content-Type: application/json' \
  -d '{"question":"ResQ 的 requestId 如何保证幂等？请先核对本地原文。"}'

# 将返回的 task_id 填入此处
TASK_ID='替换为返回的任务ID'
curl -N "http://127.0.0.1:8000/tasks/$TASK_ID/events"
curl -sS "http://127.0.0.1:8000/tasks/$TASK_ID"
curl -sS "http://127.0.0.1:8000/tasks/$TASK_ID/report"
```

`question` 去除首尾空白后须为 1—2000 字符。请求可收紧以下预算，拒绝额外字段与非法类型：

| 参数 | 默认值 | 允许范围 |
| --- | --- | --- |
| `max_seconds` | 180 | `(0, 180]` 秒 |
| `max_model_calls` | 8 | 1—8 次 |
| `max_tool_calls` | 10 | 0—10 次 |
| `max_rounds` | 3 | 0—3 轮 |

任务状态为 `queued → running → succeeded/failed`。原 Agent 的 `limited` 映射为任务失败，保留 `agent_status`、原因与部分报告。参数错误返回 `422`，未知任务 `404`，报告尚未完成 `409`，队列满或服务关闭 `503` 并附 `Retry-After`。

SSE 事件包括 `snapshot`、`task_started`、`node_started/node_completed`、`tool_started/tool_completed` 和 `task_finished`。计划完成事件包含真实研究计划；工具事件只反映实际尝试。结果先提交 SQLite，再发终态。每 15 秒无事件时发送心跳；断开 SSE 不取消任务。没有 Token 流或历史事件重放，慢读者的 64 条缓冲满时丢弃旧进度。

默认数据库为 `.data/tasks.sqlite3`。正常关闭时终止等待任务并等待运行任务结束；异常退出后的历史 `queued/running` 在下次启动标记为 `failed/service_restarted`，已完成记录仍可查询，不会自动重发模型请求。

## CLI 与 MCP

直接运行 Agent：

```bash
mkdir -p artifacts/research
.venv/bin/python agent.py 'ResQ 的确认与超时取消如何协调？' \
  --output artifacts/research/report.md
```

MCP Client 自动启动独立 stdio Server，完成初始化、工具发现和真实检索，无需生成模型密钥：

```bash
make mcp
# 自定义检索问题
HF_HUB_OFFLINE=1 .venv/bin/python -m mcp_demo.client 'ResQ requestId 如何处理重复请求？'
# 供其他 MCP Client 启动的 Server 入口
HF_HUB_OFFLINE=1 .venv/bin/python -m mcp_demo.server
```

MCP 复用本地 Embedding 缓存与 Qdrant；独立 Demo 不改变 Agent 原有 Function Calling 分发。

## 配置与数据

| 环境变量 | 默认值/用途 |
| --- | --- |
| `TECHRESEARCH_DB` | `.data/tasks.sqlite3`；API 任务数据库路径 |
| `RAG_MODE` | `server`；可显式选 `local` 本地持久库模式 |
| `QDRANT_URL` | `http://127.0.0.1:6333` |
| `QDRANT_COLLECTION` | `techresearch_day5_v1` |
| `QDRANT_PATH` | `.data/qdrant`；local 模式路径 |
| `RAG_CACHE_DIR` | `.cache/fastembed` |
| `RAG_TOP_K` | `3` |
| `HF_HUB_OFFLINE` | 已有模型缓存时设为 `1`，禁止模型下载 |

独立的入库、检索与 MCP 命令从进程环境读取检索配置，需要用 `export` 或命令前的变量赋值传入。`.env` 由现有模型配置模块加载，不是这些独立命令的统一配置入口。更换模型/分块配置时使用新 Collection，避免混用向量空间。

## 测试与评测

```bash
make test       # 离线回归，无需凭据、模型权重或运行中的 Docker
make check      # 依赖一致性、源码语法、文档链接、忽略规则与离线回归
```

已有 **135 项回归**，覆盖图状态、预算与超时、HTTP 错误、工具调用、本地检索、评测指标、任务队列、SQLite、SSE 和 MCP 输出契约。GitHub Actions 在 push/PR 时运行相同离线检查，不触发真实模型调用。

小规模真实服务验收需可用的模型/网页工具服务、Qdrant 与本地模型缓存，会产生外部 API 请求；指定一个不存在的输出目录：

```bash
.venv/bin/python scripts/validate_day7.py \
  --output artifacts/day7/my-acceptance --port 8017
```

该脚本使用独立 SQLite 库和临时服务，验证真实 Agent/SSE、队列上限、正常与异常重启及 MCP；只停止它自己启动的服务。

独立检索评测入口：

```bash
.venv/bin/python -m evaluation.runner retrieval --methods bm25
HF_HUB_OFFLINE=1 .venv/bin/python -m evaluation.runner retrieval --ks 3
.venv/bin/python -m evaluation.runner --help
```

冻结数据包含 8 篇文档、50 个 Chunk、20 道题。12 道本地题的 Top-3 实测中，BM25 与向量均命中 11/12；Recall 分别约 36.03% 与 32.48%。独立 RRF 开发集复测命中 12/12、Recall 约 40.08%，尚不能作为泛化结论，也未替换默认向量检索。断言标签与模型辅助核验仍需人工复核。

## 目录与文档

```text
agent.py / state.py          Agent 编排与运行状态
planner.py / reporter.py     计划、报告与证据引用
budget.py / http_client.py   调用预算、截止时间与错误处理
tools.py / tool_schema.py    网页工具与 Function Calling Schema
rag/                        文档、分块、Embedding、Qdrant 与检索
service/                    REST API、后台任务、SSE 与 SQLite
mcp_demo/                   独立 MCP Server / Client
evaluation/                 评测实现及受版本管理的冻结题集
knowledge/                  受版本管理的示例知识库与来源清单
scripts/                    验证、资料生成与工程检查
docs/README.md              文档分类与本地归档说明
artifacts/                  按阶段保存的原始结果、报告与日志（本地忽略）
```

文档分类、历史资料与保存规则见 [文档索引](docs/README.md)。学习笔记、阶段报告、源码汇总与个人计划分别保存在本地 `docs/learning`、`docs/reports`、`docs/source`、`docs/plans`，默认不随仓库分发。运行 `make source` 可从当前源码重新生成最终源码学习文档。

## 使用边界

本项目定位于本机单实例的 Agent 后端学习与展示，不包含用户鉴权、前端、多副本任务调度、长期记忆或 LangGraph 中间节点恢复。运行期限从实际执行开始，排队等待不计入；正常关闭可能需要等待原 180 秒预算结束。

引用编号有效不代表每个事实均得到语义验证。报告保留来源快照，私有项目规则须由本地原文支持；检索相似度不等于事实正确率，程序成功也不等于报告已通过人工审阅。
