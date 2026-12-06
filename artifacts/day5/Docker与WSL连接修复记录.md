# Docker 与 WSL 连接修复记录

日期：2026-12-06（Asia/Shanghai）。这是 Day 5 初次验收后的补充修复；当前状态优先于历史本地降级说明。

## 当前结果

- 应用：Ubuntu-24.04 正常连接且为当前选择。用户已关闭 docker-desktop 开关，实时设置核验 Ubuntu=true、docker-desktop=false。
- Docker：Windows Engine 和 Ubuntu 普通用户 CLI 均可用；新启动的 WSL 用户会话也验证通过。
- Qdrant：官方 qdrant/qdrant:v1.20.0 已实际启动，容器 healthy，restart=unless-stopped。
- API、/healthz、/readyz、/dashboard/、Collection 查询均返回 200。
- 本地入口：http://127.0.0.1:6333/dashboard/ 。只发布 127.0.0.1:6333，不发布 gRPC。
- 数据卷：techresearch-day5_qdrant_data → /qdrant/storage。
- 八篇语料、五十个 Point；重复导入仍五十个；仅重启本项目 Qdrant 后全部 Point ID 保留。
- 默认 rag-runtime.json 已由 local 切回 server；原 .data/qdrant 和初次本地记录保留。

## 1. 截图中连接失败的原因

实际注册了 Ubuntu-24.04 和 docker-desktop 两个 WSL2 发行版，默认已经是 Ubuntu。应用日志明确报：

```text
hostId=remote-wsl:docker-desktop
execvpe(/usr/bin/bash) failed: No such file or directory
```

docker-desktop 是 Docker 的内部环境，不是当前开发项目所在 Ubuntu。不能通过在其中安装 Bash、复制项目或重装 Ubuntu 来解决这个选择错误。Ubuntu 的应用连接本来就正常；关闭错误的自动连接后，持久化配置已核验为 false，当前主机仍为 Ubuntu。

日志中还出现 E: 无法挂载的提示，但 Ubuntu 命令和应用连接正常；该提示不是本次 docker-desktop 缺少 Bash 的直接原因。本次没有改动 E: 挂载或删除任何 WSL 发行版。

## 2. Socket 修复

修复前 /var/run/docker.sock 缺失，共享代理 socket 是 root:root 0755。root 访问 Engine 可成功，当前普通用户已在 docker 组但没有写权限。

经用户明确授权，使用 WSL 提供的 root 管理入口，临时恢复专用 socket 的 docker 组访问及标准链接。之后为应用 Docker 代理设置执行了一次 Docker Desktop 重启，集成自身重新创建了标准 socket：

```text
/var/run/docker.sock  root:docker 0660
```

重启后普通用户 docker version 与新 WSL 会话都通过。共享控制代理恢复为 Docker 自身默认权限。没有设置 0666，没有新增 root 常驻服务，没有安装另一套 Docker Engine。

## 3. 镜像下载修复

已有 Clash Verge 的本地 HTTP 代理监听 127.0.0.1:7897。通过该代理访问官方 registry 得到预期匿名认证响应 401，Docker Hub 元数据也可读取，说明可以建立真实连接。

仅修改 Docker Desktop 的代理设置为 manual，HTTP/HTTPS 都使用 http://127.0.0.1:7897，然后重启 Docker Desktop。系统全局代理与 Clash 配置未修改，也未读取 Clash 管理密钥。

原始 Docker 设置备份在仓库之外：

```text
/home/colaminos/.local/state/techresearch-repair-20261206/docker-settings.before.json
```

官方 pull 随后成功。镜像摘要：

```text
sha256:9bfc89f9914fc14876a88c05270685921a55b8877b254a98bcc1cc2f0a424cd2
```

以后下载镜像需要保持既有 Clash 代理运行；本地 Qdrant 查询与已经启动的容器不依赖镜像下载代理。若代理端口改变，在 Docker Desktop → Settings → Resources → Proxies 更新即可。若要撤销代理设置，可选择系统代理/直连，或从上述备份恢复并重启；不需要删除容器、镜像或 Volume。

此次 Docker 重启使原有容器短暂重连，修复后检查 ResQ 的 app/mysql/redis/rabbitmq 均 healthy；数据卷未删除。

## 4. 实际补验命令

在现有项目目录与虚拟环境执行，已真实运行：

```bash
docker version
docker pull qdrant/qdrant:v1.20.0
docker compose up -d --wait --wait-timeout 60
RAG_MODE=server HF_HUB_OFFLINE=1 .venv/bin/python -m rag.ingest --output artifacts/day5/docker-repair/ingest-server.json
HF_HUB_OFFLINE=1 .venv/bin/python -m rag.ingest --output artifacts/day5/docker-repair/ingest-server-repeat.json
HF_HUB_OFFLINE=1 .venv/bin/python -m rag.retriever 'ResQ 的预约确认与超时取消机制是如何实现的？' --project ResQ --version resq-4384437-day5-v1
.venv/bin/python -m scripts.verify_qdrant --restart
HF_HUB_OFFLINE=1 .venv/bin/python -m scripts.validate_day5 --task A --output-root artifacts/day5/docker-repair/e2e
.venv/bin/python -m unittest discover -q
wsl.exe -d Ubuntu-24.04 -u colaminos -- docker version --format '{{.Server.Version}}'
```

## 5. 数据与 Agent 验证

server 与原 local 入库的稳定 Point ID 完全一致。容器重启后的 Point 保留已经通过真实 REST scroll 查询核对，原文及元数据在服务中可查询。

Docker 模式任务 A 实际 completed，模型 deepseek-flash，LLM 五次、真实工具五次，API 返回 prompt/completion/total Token 为 22236/4049/26285，总耗时 22.069 秒。Embedding 不计入 API Token。

原始报告和完整工具轨迹位于 docker-repair/e2e/task_A.md/.json/.log。抽查确认条件 SQL 的 id/user_id/PENDING/expire_at > NOW(3)，以及 EXPIRED/行数零不释放的结论，均有对应本地原文支持；这不是全文自动语义验证。本次报告还明确不推断确认操作会失效缓存，并区分事务内 publishEvent 与提交后消息发送。

回归测试 76 项通过。初次 A/B/C 的真实本地运行和人工修订报告继续保留，不把历史运行改称 Docker 运行。

## 6. 记录位置

- docker-repair/summary.json：容器、端口、Volume、部署和连接结果。
- qdrant-verification.json：REST、Dashboard、重启前后 Point ID。
- docker-repair/ingest-server*.json：真实入库、重复导入、模型 profile 与 Chunk 清单。
- docker-repair/retrieval-server.json：独立检索原文、排名、分数和指标。
- docker-repair/unittest.log：本次回归。
- docker-repair/prior-local/：修复前验收、摘要和本地持久性记录。

当前没有遗留的 Docker/WSL 阻塞。本次未删除其他项目资源，未重置 Git，未修改 ResQ 源码。

参考：[Docker 官方 WSL 说明](https://docs.docker.com/desktop/features/wsl/)、[Docker 官方代理设置](https://docs.docker.com/desktop/settings-and-maintenance/settings/)。具体故障结论以本机日志和上述真实验证为依据。
