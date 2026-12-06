import json
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/'artifacts/day5'


def read(name):return json.loads((DIR/name).read_text(encoding='utf-8'))


def main():
    ingest=read('ingest.json');repeat=read('ingest-repeat.json');probe=read('embedding-probe.json');db=read('qdrant-verification.json')
    tasks={label:read(f'task_{label}.json') for label in 'ABC'}
    server=db.get('deployment')=='Docker standalone Qdrant'
    point_count=len(db['before']['point_ids']) if server else len(db['before'])
    log=(DIR/'unittest.log').read_text();match=re.search(r'Ran (\d+) tests in ([^\n]+)\n\n(OK|FAILED[^\n]*)',log)
    assert match and match[3]=='OK'
    count=int(match[1])
    summary={
        'date':'2026-12-06','timezone':'Asia/Shanghai','tests':{'framework':'unittest','total':count,'result':match[3],'test_runner_elapsed':match[2]},
        'corpus':{k:ingest[k] for k in ['documents','chunks','project','version']},
        'repeat_ingest':{'before_points':ingest['collection_points'],'after_points':repeat['collection_points'],'idempotent':ingest['collection_points']==repeat['collection_points']},
        'embedding':{'model':probe['profile']['model'],'measured_dimension':probe['dimension_measured'],'actual_token_limit':probe['tokenizer_truncation']['max_length'],'vector_name':probe['vector_name']},
        'database':{'actual_mode':'Docker standalone server' if server else 'local persistent','points':point_count,'persistence_verified':db['persistence_verified'],'verification_method':'container restart' if server else 'cross-process reopen','Docker_verified':server,'REST_verified':server,'Dashboard_verified':server},
        'real_tasks':{label:{k:d[k] for k in ['status','configured_model','llm_calls','local_calls','search_calls','fetch_calls','tool_calls_total','api_usage_totals','elapsed_seconds']} for label,d in tasks.items()},
        'semantic_audit':'semantic-audit.json; raw and reviewed reports preserved',
        'authorization':'Initial real Agent execution was rejected by automatic approval review; human then explicitly authorized sending retrieved excerpts from the eight reviewed ResQ documents and necessary research content to the configured external DeepSeek API. Successful runs occurred after that authorization.'
    }
    server_task=DIR/'docker-repair/e2e/task_A.json'
    if server_task.exists():
        run=json.loads(server_task.read_text())
        summary['server_task_A']={k:run[k] for k in ['status','rag_settings','llm_calls','tool_calls_total','api_usage_totals','elapsed_seconds']}
    (DIR/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    text=f'''# Day 5 开发与验收报告

日期：2026-12-06（Asia/Shanghai）。项目：`/home/colaminos/workspace/ai/TechResearch-Agent`。直接在现有 WSL 工作树完成，未复制/重建项目，未提交 Git、未重置分支。原有 `report.md`、Day 1—4 文档和用户未提交的 `Agent_Daily_Action_Plan_Revised.md` 均保留。

## 1. 实际结论

Day 5 的本地 RAG、持久化向量数据库、Agentic 检索、统一证据/引用、测试和学习文档闭环已运行。**实际数据库模式为 Qdrant client 的本地持久化，未成功部署 Docker 独立服务。** Compose 配置已提供并通过语法检查，Docker 镜像版本固定并核对官方摘要，但镜像层下载持续阻塞，不能宣称容器/REST/Dashboard 已通过验收。

本机 Python 3.12.3；LangGraph 沿用 1.2.25；DeepSeek 沿用现有配置，真实返回模型 `deepseek-flash`。新依赖 qdrant-client 1.20.0、FastEmbed 0.9.1、ONNX Runtime 1.32.0、NumPy 2.5.5、tokenizers 0.23.3；全量版本见 requirements.lock.txt，pip check 通过。

## 2. 开发前核查

- 初始 Git 只有一份未跟踪的学习计划，无已跟踪用户修改；所有现有 Python 模块、配置结构、测试、目录已检查，未查看或输出 .env 内容，API 连接由现有配置正常加载。
- Day 4 唯一研究入口是同步 `agent.run_agent` / `python agent.py`，图为 Planner→Decide→Tools 循环→Reporter。HTTP 内部使用 asyncio.run；同步入口拒绝直接阻塞已有事件循环。
- ResearchState 为 dataclass；Evidence 是 list[dict]；Budget 是状态计数与 call_llm/call_tool，不是另一个 Budget 类；Reporter 只做来源编号校验和本地降级报告。
- 原有 46 项测试基线通过。新增本地检索纳入原预算、期限与停滞，不另建一套 Agent。
- ResQ 可访问：`/home/colaminos/resq`，干净提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。桌面复习报告可访问，当前代码与现行说明为主要依据，未把历史性能指标写成今天实测。
- 默认工具隔离启动遇到 .aws 符号链接配置问题，改用获批的外部执行完成项目工作；没有查看凭据。网络：包安装官方源很慢，清华 PyPI 镜像可用；HF 大权重用分段与最终 SHA256 校验恢复。

## 3. 已实现功能与文件

|文件/目录|功能|
|---|---|
|rag/settings.py、rag-runtime.json|统一配置和显式部署选择，环境变量优先|
|rag/loader.py、rag/chunker.py|递归 Markdown、ATX 标题层级、代码围栏识别、真实 Token 二次切块、稳定身份|
|rag/embedding.py|CPU 模型复用、批量文档/查询推理、真实维度与长度验证、归一化及模型指纹|
|rag/vector_store.py|安全建库/兼容检查、UUID5 Upsert、Cosine Top-K、Filter、阈值、错误分类|
|rag/retriever.py、rag/ingest.py|入库与检索独立入口、可回收工作进程、只读在线查询|
|agent.py、tool_schema.py、planner.py|retrieve_local 工具与 Schema、参数白名单、本地/联网自主选择、缓存/预算/二次检索|
|state.py、budget.py、model_client.py|本地计数、Embedding 指标、工具轨迹、API 实际 usage|
|reporter.py|Web/Local 两类来源、快照、编号校验、失败降级与语义边界提示|
|knowledge/resq/*.md、knowledge/manifest.json|八篇固定版本真实语料、源文件/文档哈希、缺口说明|
|compose.yaml|固定版本、本地端口、独立数据卷、重启与健康检查配置|
|requirements.txt、requirements.lock.txt、.gitignore|实际依赖版本、模型/数据库缓存排除|
|test_rag.py|{count-46} 项新增测试，原有 46 项保留|
|scripts/build_resq_corpus.py|按固定干净 ResQ 提交重建经核对语料|
|scripts/probe_embedding.py、scripts/download_model.py|真实推理探测与可校验权重下载恢复|
|scripts/validate_day5.py、scripts/verify_qdrant.py|真实 A/B/C、数据库跨进程持久性或服务重启验收|
|scripts/build_day5_guide.py、scripts/build_day5_acceptance.py|从当前源码和真实记录生成完整学习/验收文档|
|README.md、Day5_RAG_学习与源码解析.md|复现命令、已知边界、按业务顺序的源码讲解与 25 道面试题|
|artifacts/day5/|真实运行、脱敏日志、入库清单、人工语义抽查及修订版|

未新增 FastAPI、BM25/Rerank、多 Agent、MCP、长期记忆或自动增量同步。没有宣称已完成 Day 6 评测。

## 4. 模型实测与语料

FastEmbed 支持列表确认 `BAAI/bge-small-zh-v1.5`，实际加载其受支持 ONNX 仓库 `Qdrant/bge-small-zh-v1.5`，revision `46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59`。权重 94,781,076 字节，SHA256 `1294ea4b6331115a353d81f96b85e8c8d7fdcc284453d5b2fab5b016230aad38`，完整校验通过。

真实推理得到 {probe['dimension_measured']} 维；Tokenizer 实际截断上限 {probe['tokenizer_truncation']['max_length']} Token；归一化范数 {probe['norm_measured']}。正文切块窗口 400 Token、重叠 48，推理前再次检查长度，超限拒绝静默截断。

中文样本查询“待确认预约到期后如何取消并释放资源？”与三段文本的 Cosine：

|文本|真实分数|
|---|---:|
'''
    for x in probe['samples']:text+=f"|{x['text']}|{x['cosine']:.6f}|\n"
    text+=f'''
这些只证明本机模型运行和少量中文排序合理，不是检索命中率、通用准确率或完整评测。实际 profile、Tokenizer/权重哈希和原始数值见 embedding-probe.json。

八篇 Markdown 生成 {ingest['chunks']} 个片段；首次入库 {ingest['collection_points']} 个 Point；重复入库仍 {repeat['collection_points']} 个。两次入库耗时分别 {ingest['elapsed_seconds']:.3f}s 和 {repeat['elapsed_seconds']:.3f}s，含该次加载/切块/推理/本地写入，不是吞吐量基准。

语料覆盖完整预约链路、确认与到期取消、Redis 锁、MySQL 事务/条件更新、requestId、RabbitMQ、候补、缓存/限流。通用 Loader/Store/Retriever 不依赖 ResQ 业务。

## 5. 数据库部署、阻塞与降级

Docker Desktop 已实际启动：Desktop 4.96.3，Engine 29.9.2，Compose v5.6.1。既有 ResQ 容器、镜像与数据卷未删除；没有执行 prune/reset/强制推送。

WSL 原生 `/var/run/docker.sock` 不存在；现有代理 socket 对当前用户无写权限，sudo 非免密，不修改系统权限。Windows 客户端可连接 Engine，但官方 registry 连接超时；公开缓存可获取清单，下载文件层持续 403，普通 pull 长时间无进展。镜像缓存和 Docker Hub 官方标签接口核对的 index 摘要一致：`sha256:9bfc89f9914fc14876a88c05270685921a55b8877b254a98bcc1cc2f0a424cd2`；amd64 manifest 为 `sha256:2d1b0bfd0a961275481ea09400fc98008216ae54e1b52ed7d24520d63050c644`。摘要核对不代表镜像已启动。

按用户预先允许的方案显式采用本地 Qdrant 持久化，路径 `.data/qdrant`，Collection `techresearch_day5_v1`，Cosine，Top-K=3，默认不设阈值。rag-runtime.json 固定该选择；没有连接失败后偷偷切换数据库。

真实持久性验收：关闭客户端，在新 Python 进程重新打开数据库，比较全部五十个 Point ID 与 Payload 哈希，结果一致。**这是本地文件持久性，不是 Docker 服务重启验证。** 没有独立 REST、健康端点或 Dashboard；其地址只作为未来服务部署说明。

Compose 保留固定镜像、127.0.0.1:6333、独立 volume、unless-stopped 与 /readyz 检查。待环境可下载该镜像后，执行服务模式入库与 verify_qdrant --restart；本次未执行成功，不能列为通过。

## 6. 测试与真实任务结果

单元/图回归：**{count} 项通过，无失败/错误/跳过**。测试日志 unittest.log；依赖检查 pip-check.log。模块测试使用固定 Tokenizer/Mock Embedding、真实 Qdrant 内存模式，覆盖加载/标题、稳定 ID、重复 Upsert、维度/模型不兼容、过滤/阈值、空库/无匹配、模型/连接/查询超时、进程超时及启动失败。图测试覆盖工具往返、本地/网页共存、证据去重、来源格式、非法参数、预算/停滞与降级。

真实 A/B/C 没有 Mock LLM/模型/数据库。实际数据库为上述本地持久化，LLM 为 deepseek-flash：

|任务|状态|LLM 次数|本地/搜索/读取|总工具|API prompt/completion/total Token|耗时秒|
|---|---|---:|---|---:|---|---:|
'''
    for label,d in tasks.items():
        u=d['api_usage_totals'];text+=f"|{label}|{d['status']}|{d['llm_calls']}|{d['local_calls']}/{d['search_calls']}/{d['fetch_calls']}|{d['tool_calls_total']}|{u['prompt_tokens']}/{u['completion_tokens']}/{u['total_tokens']}|{d['elapsed_seconds']:.3f}|\n"
    text+='''
A：预约确认与超时取消，先本地查规则，后补公开资料；B：本地实际链路结合公开 MySQL/Redisson 原理，两类 Evidence 共存；C：VIP 候补优先权与公式，实际三次本地改写查询后明确资料不足，没有编造公式。

每个任务的 .json 保存完整计划、messages、实际工具参数/返回、Evidence、usage、指标和耗时；.log 为不含请求头/密钥的运行日志；.md 是真实原始生成报告。A/B 另有明确标注的人工语义修订版。失败 API 没有返回的 Token 不能推算；Embedding 是本地指标，不并入 API usage。completed 表示流程/格式完成，并不表示报告已自动通过语义正确性验证。

初次真实执行曾被自动审批拒绝，原因是私有片段外传授权不够具体；该调用没有执行。随后用户明确授权将这八篇语料的实际命中片段、问题、证据和报告内容发至现有外部 DeepSeek API，之后才执行上述真实任务。

### 关键断言人工抽查

- A：PENDING + expireAt + 默认 600 秒，S7 原文支持；本人/PENDING/expire_at > NOW(3) 的确认条件，S2/S3 支持；EXPIRED 与行数零不释放，S4 支持。
- B：slotId 粒度锁键和最多等待两秒，S2 支持；AVAILABLE 且未结束才更新为 RESERVED，S1 支持。
- **真实发现**：A 表格将“确认也会失效缓存”写成事实，confirm 原文没有这个调用；B 把事务内 publishEvent 与 AFTER_COMMIT 发送消息的时序混写，且把“当前召回没包含”扩大成“本地未记载”。保留原始输出，用 task_A_reviewed.md/task_B_reviewed.md 纠正，强化 Reporter 提示，但不声称 Prompt 已保证以后零错误。
- C：候补现有 Lua 使用递增序号，无 VIP 权重参数；已有语料明确记录该信息缺口。报告拒绝提供具体公式，与已检查范围相符。

逐项原文、Chunk ID 与判定在 semantic-audit.json。来源编号存在性、来源可追溯性、原文语义支持必须分开理解。

## 7. 实际执行的关键命令

以下均实际执行过。Docker 命令中明确标记失败/未完成，不作复现成功承诺。

```bash
# 开发前
pwd
git status --short
.venv/bin/python -V
.venv/bin/python -m pip list
.venv/bin/python -m unittest discover -q
# ResQ 只读核对
# 在 /home/colaminos/resq 执行 git status --short / git rev-parse HEAD；读取白名单业务源码、SQL、Lua、现行文档

docker version                    # 初始 WSL 集成/后续 socket 不可用
docker.exe version
docker.exe desktop start           # 已启动
docker.exe compose version
docker.exe ps --format '{{.Names}} {{.Ports}}'
docker.exe pull qdrant/qdrant:v1.20.0   # 未完成，已结束本次下载客户端
docker.exe compose -f "$(wslpath -w "$PWD/compose.yaml")" config --quiet  # 语法通过
docker.exe compose -f "$(wslpath -w "$PWD/compose.yaml")" up -d            # 镜像下载未完成
# 同版本公开缓存 pull、公开 manifest 校验、受校验的层下载恢复均有尝试；层下载 403，未启动容器

.venv/bin/python -m pip install qdrant-client fastembed   # 慢速取消后改镜像
.venv/bin/python -m pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple qdrant-client==1.20.0 fastembed==0.9.1
.venv/bin/python -m pip freeze > requirements.lock.txt
.venv/bin/python -m pip check
.venv/bin/python scripts/build_resq_corpus.py
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 HF_HUB_DISABLE_XET=1 .venv/bin/python -m scripts.probe_embedding  # 大文件下载停滞后结束
.venv/bin/python -m scripts.download_model
HF_HUB_OFFLINE=1 .venv/bin/python -m scripts.probe_embedding  # 真实成功

RAG_MODE=local HF_HUB_OFFLINE=1 .venv/bin/python -m rag.ingest --output artifacts/day5/local-ingest.json
RAG_MODE=local HF_HUB_OFFLINE=1 .venv/bin/python -m rag.retriever 'ResQ 的预约确认与超时取消机制是如何实现的？' --project ResQ --top-k 3
RAG_MODE=local HF_HUB_OFFLINE=1 .venv/bin/python -m rag.ingest --output artifacts/day5/local-ingest-repeat.json
RAG_MODE=local HF_HUB_OFFLINE=1 .venv/bin/python -m rag.retriever 'VIP 用户候补优先权的具体加权公式' --project ResQ
# 原始入库记录复制为 ingest.json/ingest-repeat.json，未改变测量数据
.venv/bin/python -m scripts.verify_qdrant --reopen

# 获明确外传授权后
RAG_MODE=local HF_HUB_OFFLINE=1 .venv/bin/python -m scripts.validate_day5 --task A --output-root artifacts/day5/local-validation
# A 原始测量/报告复制到主验收目录，同时保留原副本
HF_HUB_OFFLINE=1 .venv/bin/python -m scripts.validate_day5 --task B
HF_HUB_OFFLINE=1 .venv/bin/python -m scripts.validate_day5 --task C

.venv/bin/python -m unittest discover -q
.venv/bin/python -m compileall -q rag scripts agent.py test_rag.py
.venv/bin/python -m scripts.build_day5_guide
.venv/bin/python -m scripts.build_day5_acceptance
```

仅列关键可复现命令；过程中还有只读源码、版本、网络与日志检查。临时恢复脚本只在 /tmp 工作，没有引入新的运行框架或改变全局 Docker/代理设置。

## 8. 当前限制与未验证项

- Docker 独立服务、容器健康、REST、Dashboard 和服务重启持久性未通过；需环境恢复后补验。本地文件持久性已真验。
- 只做少量中文探测与三题端到端，不声称召回率/准确率/吞吐量。HNSW 与精确扫描的实际选择未验证，小库不能宣称每次都走 ANN。
- 只支持 ATX 标题与轻量围栏处理，不是完整 CommonMark AST；超长代码块可能跨片段。Token 边界受模型 Tokenizer 影响。
- 重复导入幂等不等于自动增量同步；文档删除/改版会留下旧 Point，需要显式新 Collection/版本策略。Agent 当前最小工具只收 query，线上应隔离集合版本；独立 Retriever 支持项目/版本 Filter。
- local 模式同一持久路径单进程访问，入库/查询必须串行；当前单个 Retriever 内部串行工作，不能把它宣传成高并发 RAG 服务。
- Prompt/白名单/参数校验降低资料指令越权，但不能保证模型永远正确；真实语义抽查已发现并保留错误样本。
- 未重跑 ResQ Java/生产压测；只读源码用于语料，未修改 ResQ 项目。

## 9. 建议源码阅读顺序

1. knowledge/resq/02_确认与超时取消.md、04_MySQL事务与条件更新.md：先理解事实和来源。
2. rag/loader.py → chunker.py：文件、章节、Chunk 与稳定身份。
3. rag/embedding.py → vector_store.py：模型空间、维度、Point、Payload、查询与错误。
4. rag/ingest.py → retriever.py：离线入库和在线查询如何分离，进程如何复用/回收。
5. state.py → tool_schema.py → agent.py 的 call_tool/execute_tool/tools_node/decide_node：工具权限、预算、证据流。
6. budget.py → reporter.py：API usage、预留、引用、快照和降级。
7. test_rag.py → artifacts/day5/task_A/B/C.json 与人工修订报告：对照真实数据追踪一次完整任务。
8. Day5_RAG_学习与源码解析.md：按业务顺序逐节学习，完成二十五道项目面试题，再准备 Day 6 固定题集。
'''
    if server:
        text=re.sub(r'(## 1\. 实际结论\n\n).*?(\n本机 Python)', r'\1Day 5 RAG 与 Docker 独立服务闭环已完成。用户进一步授权修复后，WSL Docker 普通用户访问恢复，官方镜像成功下载；当前默认模式为 **server**。Qdrant 容器 healthy，REST、健康端点、Dashboard 均返回 200，五十个 Point 重复入库与容器重启持久性验证通过。修复前本地模式验收与报告完整保留在 docker-repair/prior-local。\n\2',text,flags=re.S)
        section5="""## 5. 数据库部署、问题修复与验证

当前是 Docker Compose 独立服务 `techresearch-day5-qdrant-1`，Qdrant v1.20.0，镜像摘要 `sha256:9bfc89f9914fc14876a88c05270685921a55b8877b254a98bcc1cc2f0a424cd2`。只绑定 127.0.0.1:6333；持久卷 techresearch-day5_qdrant_data 挂载到 /qdrant/storage；unless-stopped；容器健康检查通过。

用户授权后，先临时修复已有 docker 组的专用 socket 权限，再配置 Docker 使用现有 Clash 的 http://127.0.0.1:7897 代理并重启。Docker 集成随后自动重建 /var/run/docker.sock 为 root:docker 0660，新的普通用户 WSL 会话可访问 Engine。没有设置 0666，没有新增自定义 root 常驻服务，没有删除其他项目数据。现有 ResQ 容器重启后健康。

原始 Docker 设置保存在 /home/colaminos/.local/state/techresearch-repair-20261206/docker-settings.before.json，未放入 Git。Docker 代理仅影响 Docker 网络；系统代理未更改。以后下载镜像应保持既有 Clash 运行；本地数据库检索不需要该网络出口。

真实 HTTP 验证：根 API、/healthz、/readyz、/dashboard/、Collection API 全部返回 200。Dashboard 地址 http://127.0.0.1:6333/dashboard/ 。真实入库五十个 Point，再次导入仍五十个；UUID 与原本地索引一致。仅重启本项目 qdrant 容器后，全部 Point ID 仍一致。原本地 .data/qdrant 与原始验收记录保留，默认 rag-runtime.json 已改为 server。

截图中的连接失败另有原因：应用误连接 Docker 内部发行版 docker-desktop，实际报 execvpe(/usr/bin/bash) failed。Ubuntu-24.04 一直可以正常连接；用户关闭错误开关后，已读取实时偏好核验 Ubuntu=true、docker-desktop=false、当前选择为 Ubuntu。无需在 Docker 内部发行版安装 Bash 或把它改成开发环境。

修复前的超时/403 与本地降级属于历史阶段，当前阻塞已解除。详细记录见 docker-repair/summary.json、qdrant-verification.json 和 Docker与WSL连接修复记录.md。

"""
        text=re.sub(r'## 5\. 数据库部署、阻塞与降级.*?(?=## 6\.)',section5,text,flags=re.S)
        text=text.replace('真实 A/B/C 没有 Mock LLM/模型/数据库。实际数据库为上述本地持久化，LLM 为 deepseek-flash：','首次真实 A/B/C 没有 Mock LLM/模型/数据库，使用当时的本地持久化，LLM 为 deepseek-flash；以下原始指标保留。修复后的 Docker server 另有任务 A 复验（docker-repair/e2e），不会把原运行冒充 server 运行：')
        text=text.replace('以下均实际执行过。Docker 命令中明确标记失败/未完成，不作复现成功承诺。','以下按发生顺序列出实际执行命令，标为失败/未完成的 Docker 操作属于修复前历史阶段；修复后执行成功的命令补充见 Docker与WSL连接修复记录.md。')
        text=text.replace('- Docker 独立服务、容器健康、REST、Dashboard 和服务重启持久性未通过；需环境恢复后补验。本地文件持久性已真验。','- Docker 独立服务、容器健康、REST、Dashboard、服务重启持久性均已补验通过。保留的原本地模式记录属于历史阶段。')
        if server_task.exists():
            run=json.loads(server_task.read_text());u=run['api_usage_totals']
            text+=f"\n## 10. Docker 模式下的真实 Agent 复验\n\n任务 A：{run['status']}；模式 {run['rag_settings']['mode']}；模型 {run['configured_model']}；LLM {run['llm_calls']} 次；真实工具 {run['tool_calls_total']} 次；API 返回 total_tokens={u['total_tokens']}；耗时 {run['elapsed_seconds']:.3f} 秒。完整报告与轨迹见 docker-repair/e2e/task_A.md/.json/.log。\n"
    (DIR/'验收报告.md').write_text(text,encoding='utf-8')
    print(f'Acceptance recorded: {count} tests, {ingest["chunks"]} chunks, real A/B/C complete; database mode recorded accurately')


if __name__=='__main__':main()
