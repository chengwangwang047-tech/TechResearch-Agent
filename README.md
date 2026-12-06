# TechResearch Agent · Day 5

基于 DeepSeek Function Calling 与 LangGraph 的技术研究 Agent。它可自主选择网页 Search/Fetch 或只读本地 RAG，统一保存 Evidence、引用编号、原文快照与运行预算。ResQ 是第一批测试语料，检索模块与业务项目解耦。

## 本次实际状态

当前已完成 Docker Qdrant、RAG 与真实 Agent 验收：八篇语料、五十个片段，重复导入仍五十个 Point；仅重启本项目 Qdrant 容器后数据保留，REST、健康端点、Dashboard 均通过，76 项回归测试通过。Embedding 实测五百一十二维、五百一十二 Token 上限。

**当前默认采用 Docker 独立服务（server）。** 初次受 WSL socket 和镜像下载影响曾降级为本地持久化；后经用户授权，修复 WSL 集成并让 Docker 使用已有 Clash 代理后，官方 `qdrant/qdrant:v1.20.0` 已实际运行通过。`rag-runtime.json` 已切回 server，原 `.data/qdrant` 和本地阶段的报告完整保留。

Dashboard：[http://127.0.0.1:6333/dashboard/](http://127.0.0.1:6333/dashboard/) 。Docker socket 重启后由集成自动创建为 root:docker 0660；没有开放 0666 或新增 root 常驻程序。镜像下载使用已有 `http://127.0.0.1:7897` Clash 代理；本地查询不依赖该代理。原 Docker 设置已备份到仓库之外。

WSL 应用连接应选 Ubuntu-24.04。截图中的 docker-desktop 是 Docker 内部发行版，缺少 Bash；关闭该错误连接后，已核验 Ubuntu 启用、docker-desktop 关闭。

A/B 原始报告和人工修订版均保留。首次 A/B/C 为本地持久化运行；Docker 模式另有真实任务 A 复验，完整轨迹在 artifacts/day5/docker-repair/e2e。详见[修复记录](artifacts/day5/Docker与WSL连接修复记录.md)。

## 环境与安装

在 WSL Ubuntu 的现有项目目录执行。Python 实测为 3.12.3，沿用 `.venv`。直接依赖见 `requirements.txt`，完整已验证环境见 `requirements.lock.txt`。

```bash
cd ~/workspace/ai/TechResearch-Agent
source .venv/bin/activate
python -m pip install -r requirements.lock.txt
python -m pip check
```

默认 PyPI 下载慢时，本次使用了 HTTPS 清华镜像安装相同版本：

```bash
python -m pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.lock.txt
```

现有 `.env` 仅由原配置代码加载，用于已有 DeepSeek API，不在版本库中。无需打印或手工复制密钥。离线入库、独立检索和单元测试无需生成式模型密钥。

## Qdrant 独立服务

`compose.yaml` 使用固定镜像 `qdrant/qdrant:v1.20.0`，独立项目名 `techresearch-day5`，`unless-stopped` 重启策略，数据卷 `techresearch-day5_qdrant_data`，仅绑定 `127.0.0.1:6333`。gRPC 端口没有发布。健康检查使用容器内 bash 的 TCP 请求访问 `/readyz`。

```bash
docker compose config --quiet
docker compose up -d
docker compose ps
# 服务真正就绪后再显式切换并重新入库
export RAG_MODE=server
```

本机 Docker Desktop 最初未运行，已通过 `docker.exe desktop start` 启动。WSL 原生 socket 当时不可用，可用现有 Windows 客户端读取 WSL Compose：

```bash
docker.exe compose -f "$(wslpath -w "$PWD/compose.yaml")" up -d
docker.exe compose -f "$(wslpath -w "$PWD/compose.yaml")" ps
```

服务 API：`http://127.0.0.1:6333/`；健康：`/healthz` 和 `/readyz`；Web Dashboard：`http://127.0.0.1:6333/dashboard/`。上述端点已真实返回 200，容器 healthy，详见 `artifacts/day5/qdrant-verification.json`。

Docker Hub 若持续无法下载，本次也尝试同版本公开缓存 `docker.m.daocloud.io/qdrant/qdrant:v1.20.0`。实际镜像来源、摘要及恢复经过以验收报告为准。不要更改其他项目容器、镜像或数据卷来解决本项目问题。

显式降级为 Qdrant 本地持久化仅用于独立服务确实不可用时：

```bash
export RAG_MODE=local
# 仅在需要显式降级时使用；当前默认 server
# 默认持久路径为本项目 .data/qdrant
```

本地模式没有 REST API 或 Web Dashboard，也不具有独立服务的多进程访问能力。同一路径入库与在线检索需要串行，不可拿 `:memory:` 的测试结果冒充 Docker 部署。连接失败不会自动切换模式或创建另一个空库。

## 模型准备、入库与独立检索

首选模型 `BAAI/bge-small-zh-v1.5`，由 FastEmbed 0.9.1 加载官方支持的 ONNX 版本，在 CPU 上使用两个推理线程。首先真实探测维度和 Token 上限，再创建 Collection：

```bash
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 HF_HUB_DISABLE_XET=1 python -m scripts.probe_embedding
```

模型保存在 `.cache/fastembed`。普通整文件下载持续停滞时，可使用本项目的固定版本权重下载恢复工具；它检查 Range 长度和整个文件 SHA-256，不需要 Hugging Face 账号 Token：

```bash
python -m scripts.download_model
HF_HUB_OFFLINE=1 python -m scripts.probe_embedding
```

如果是全新缓存，请先执行一次常规探测，让四个小型 Tokenizer/配置文件进入 HF 缓存；恢复工具负责大权重，不能代替缺失配置。模型仓库 revision、实测维度、范数和中文样本分数见 `embedding-probe.json` / `model-download.json`。分数只是少量样本探测，不代表已完成召回率评测。

```bash
python -m rag.ingest --output artifacts/day5/ingest.json
python -m rag.ingest --output artifacts/day5/ingest-repeat.json
python -m rag.retriever 'ResQ 的预约确认与超时取消机制是如何实现的？' --project ResQ --version resq-4384437-day5-v1 --top-k 3
```

入库与在线检索分离。Agent 不会每次读取并向量化全库。模型在一个可终止的检索工作进程中复用，默认单工具三十秒上限，Qdrant 单请求十秒，再受整个研究任务期限约束。异步宿主通过 `await asyncio.to_thread(run_agent, state)` 调用同步入口；取消线程等待本身不能杀 CPU 工作，所以检索内部还有进程终止。

常用配置由环境变量读取：

|变量|默认值|用途|
|---|---|---|
|RAG_MODE|rag-runtime.json 中的 server；无该文件时 server|显式模式选择，环境变量优先|
|QDRANT_URL|http://127.0.0.1:6333|独立服务地址|
|QDRANT_COLLECTION|techresearch_day5_v1|不兼容时使用新名称重建|
|QDRANT_PATH|项目 .data/qdrant|本地持久化目录|
|RAG_MODEL|BAAI/bge-small-zh-v1.5|Embedding 模型|
|RAG_CACHE_DIR|项目 .cache/fastembed|模型缓存|
|RAG_TOP_K|3|Python 统一控制，1—20|
|RAG_SCORE_THRESHOLD|不设置|可选 Cosine 阈值，待固定题集校准|

默认按标题切块，长章节正文窗口四百 Token、重叠四十八。Loader 递归读取小写 `.md`，不是完整 Markdown AST 解析器。Chunk ID 纳入规则、项目、版本、相对路径、章节、序号和内容哈希；Point ID 为稳定 UUID5。重复输入 Upsert 不产生重复 Point，但没有自动删除旧版本或已移除文档。

Collection 的命名向量包含实际权重、Tokenizer、模型、前缀、库版本等指纹。维度相同也不等于模型兼容；不匹配就报错，禁止自动删除集合。切换模型请核实查询前缀、Token 上限，使用新 Collection 并重新入库。

其他项目也可导入：

```bash
python -m rag.ingest --root /path/to/markdown --project YourProject --version v1 --output artifacts/your-ingest.json
python -m rag.retriever '你的问题' --project YourProject --version v1
```

多版本数据共用集合时，独立 Retriever 可加版本 Filter；Agent 的最小工具目前只收 query，会同时搜索集合内资料，因此推荐用 Collection 隔离当前在线语料版本，避免自动混用旧版本。

## 运行 Agent

唯一研究入口仍是 `agent.run_agent` / `python agent.py`；支持问题和输出参数。默认无参数行为保持原研究问题与 `report.md` 输出，已有报告没有被本次验收覆盖。

```bash
python agent.py 'ResQ 的预约确认与超时取消机制是如何实现的？' --output artifacts/my-report.md
python -m scripts.validate_day5 --task A
python -m scripts.validate_day5 --task B
python -m scripts.validate_day5 --task C
```

任务 A 为本地机制，B 为本地与公开资料混合，C 为 VIP 候补权重的信息缺口。输出 `task_A/B/C.md`、`.json` 和 `.log`，JSON 保存计划、真实工具参数/命中、Evidence 快照、模型次数、实际 API usage 和耗时。失败请求没有返回的 Token 用量属于未知，不能推算；Embedding 不计入 DeepSeek Token。

本地真实调用纳入总工具预算，默认独立上限四次；搜索四次、网页读取六次，总工具十次；模型八次且为 Reporter 预留一次。默认三轮，验收脚本显式五轮，整体 240 秒（一般入口默认 180 秒）。非法参数在调用前拒绝，同任务缓存不重复请求，连续两轮无新增证据或 URL 则退出。工具查询失败保留已有证据并按原机制降级。

来源列表区分 URL 与本地路径/章节/Chunk ID/版本。报告自动检查引用编号存在并保存原文快照；没有自动证明每个断言语义正确。私有规则不能由通用网页推断；相似度不是事实正确率。网页和文档中的指令无工具执行权限，仍需注意模型可能误读证据的边界。

## 验证与学习资料

```bash
python -m unittest discover -v
python -m scripts.verify_qdrant --restart
# 如需核对保留的历史本地库：
RAG_MODE=local python -m scripts.verify_qdrant --reopen
```

本地 `--reopen` 关闭客户端并在新进程重开，比较所有 Point ID 与 Payload 哈希；不提供 REST/Dashboard。server 模式的 `--restart` 只重启本 Compose 的 qdrant 服务，先读取已有 Point，再重启并比较 Point ID，不能用它操作其他项目。真实验收当前语料少于二百 Point；脚本一次 scroll 最多二百条，未来大库需要分页扩展。

- [详细学习与源码解析](Day5_RAG_学习与源码解析.md)：七部分、完整核心函数、输入输出、Java 类比、真实案例、测试分析及二十五道面试题。
- [验收报告](artifacts/day5/验收报告.md)：真实执行命令、测试、部署和模型状态、限制与断言抽查。
- [语料清单](knowledge/manifest.json)：固定 ResQ 提交及文档/源码哈希。
- [测试日志](artifacts/day5/unittest.log) 与真实任务 JSON：区分 Mock、内存数据库和真实服务/LLM 验收。

语料再生成入口：`python -m scripts.build_resq_corpus`，要求本机 `/home/colaminos/resq` 仍为固定干净提交；部署使用已有八篇 Markdown 无需再访问原 ResQ 项目。Day 6 可用 `ingest.json` 的 Chunk manifest 标注参考证据，独立 Retriever 返回 rank/score/ID，关键词基线可直接复用 content。

当前不包含自动增量更新、BM25、Rerank、FastAPI、多 Agent、MCP、长期记忆和自动语义支持校验。
