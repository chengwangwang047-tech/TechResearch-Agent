# TechResearch Agent 的 LangGraph 迁移报告

2026-12-03 · 项目学习与实习面试复盘

## 1. 迁移前后的架构

迁移起点是 `main` 上的 `838ccf182563157cff0dd42d02d7862e8b78c3a0`（`day03`）。修改前，Git 对照显示跟踪文件与该提交一致，工作区没有额外的非忽略文件。这份提交保留了可恢复的原生实现。可以用 `git show 838ccf1:agent.py` 阅读原来的循环。

原生入口依次调用 Planner、`run_agent()` 和 Reporter。循环本身负责检查模型响应、执行工具、写回状态以及决定何时退出。

```mermaid
flowchart TD
    P["generate_plan"] --> D["run_agent 循环中的模型决策"]
    D -->|"请求工具且预算允许"| T["执行工具并追加结果"]
    T --> D
    P -->|"规划失败"| R["generate_report"]
    D -->|"证据足够、受限或失败"| R
    R --> O["写入 report.md"]
```

迁移后，`agent.py` 的 `build_graph()` 注册四个节点。CLI 由 `run_agent()` 调用编译后的图，再将最终报告写入当前目录的 `report.md`。工作流继续调用原有 `planner.py`、`reporter.py`、`model_client.py` 和 `tools.py`。

```mermaid
flowchart TD
    S["START"] --> P["planner"]
    P -->|"research"| D["decide"]
    P -->|"report"| R["reporter"]
    D -->|"tool_batch"| T["tools"]
    T --> D
    D -->|"report"| R
    R --> E["END"]
```

## 2. 文件与职责

| 文件 | 变更 | 职责 |
|---|---|---|
| `agent.py` | 修改 | 四个节点、两个条件路由、`build_graph()`、`run_agent()` 和 CLI。保留 `execute_tool()` 的工具校验及正文证据收集 |
| `state.py` | 修改 | 用现有 `ResearchState` dataclass 作为图的 schema，补充可配置总预算和 `research_result` |
| `budget.py` | 修改 | `call_llm()` 从 State 读取总上限，对研究阶段的上限取更严格的值 |
| `model_client.py`、`tools.py` | 修改 | 移除独立演示入口，保留 DeepSeek、Search 和 Fetch 的请求实现 |
| `test_agent.py` | 修改 | 替换此前使用过时 patch 路径和参数签名的脚本，加入节点级与图级 Mock 测试 |
| `requirements.txt` | 新增 | 固定三项直接依赖版本 |
| `LangGraph_Migration_Report.md` | 新增 | 迁移对照、状态轨迹、验收记录与面试准备 |

本次没有删除文件。原有 `planner.py`、`reporter.py`、`config.py`、`http_client.py` 和 `tool_schema.py` 均可对照原提交阅读。原生 `run_agent(state, max_rounds=…)` 返回研究结论或退出原因，迁移后 `run_agent(ResearchState(question=…, max_rounds=…))` 返回完整最终 State，研究结论或退出原因在 `research_result`，最终 Markdown 在 `report`。

## 3. 原生循环与图编排的代码对照

原生 `838ccf1:agent.py` 的 `run_agent()` 节选，保留关键控制语句。

```python
while state.llm_calls < max_model_calls - 1:
    # 构造动态预算提示并调用模型
    result = call_llm(state, messages, tools=TOOLS,
                      max_calls=max_model_calls - 1)
    # 检查 finish_reason、证据和预算
    state.messages.append(message)
    state.rounds += 1
    for tool_call in tool_calls:
        tool_result = execute_tool(state, tool_call)
        # 附加含 tool_call_id 的工具结果
```

现有 `agent.py:build_graph()` 中，节点之间的连接表达同一个循环。

```python
graph.add_edge(START, "planner")
graph.add_conditional_edges(
    "planner", after_plan, {"research": "decide", "report": "reporter"}
)
graph.add_conditional_edges(
    "decide", after_decision, {"tool_batch": "tools", "report": "reporter"}
)
graph.add_edge("tools", "decide")
graph.add_edge("reporter", END)
```

一次 `decide_node()` 至多请求模型一次。一次 `tools_node()` 内的 `for` 负责顺序处理同一条模型消息中的多个工具请求。跨轮的重复执行来自 `tools → decide` 回边。

## 4. State 的传递和更新

`StateGraph(ResearchState)` 声明每个字段在图里的状态通道。入口将 `vars(state)` 交给 `invoke()`。节点参数是 `ResearchState`，节点返回包括已更新字段的字典。LangGraph 保留未更新的字段，对本项目中返回的字段使用默认覆盖语义。最终输出映射由 `ResearchState(**result)` 还原。 [官方 Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)

| State 字段 | 写入规则 |
|---|---|
| `question`、`max_rounds`、`max_model_calls`、`max_tool_calls` | 入口提供 |
| `plan` | Planner 解析并校验后一次写入，保留 1～3 条研究要点 |
| `messages` | Planner 建立 system/user 历史。决策节点追加有效 assistant 消息，工具节点追加整批 tool 消息。每次返回完整的新列表，由 LangGraph 覆盖该字段 |
| `evidence` | 工具节点先复制列表，Fetch 成功后按 URL 查重，再返回完整的新列表 |
| `rounds` | 每执行一批工具加一 |
| `llm_calls`、`search_calls`、`fetch_calls` | 节点返回绝对累计值。真实尝试前计数，调用抛异常也占预算 |
| `status`、`need_more`、`research_result` | 停止研究时写入状态和原因。`need_more` 描述研究阶段是否得到可交给 Reporter 的结果 |
| `report` | Reporter 返回最终 Markdown，并更新最终状态和模型调用次数 |

`dataclasses.replace(state)` 建立局部副本，使原来的 Planner、预算和 Reporter 函数可以继续修改局部对象。它是浅拷贝，所以 `tools_node()` 另外复制会被原有 `execute_tool()` 追加的 `evidence`。消息更新用列表展开创建新列表。动态预算提示只加入本次发给模型的 system 消息，下一轮重新计算剩余次数。

如果给 `messages` 添加拼接 reducer，同时保留 `[*state.messages, *replies]` 的节点返回形式，假设旧历史长度为 3，节点返回长度为 4，拼接后长度就会变成 7。本项目每一步只有一个写入节点，因此使用覆盖语义即可得到正确的 4 条消息。

## 5. 节点与边怎样执行

`compile()` 将节点、状态通道与边编译成可执行图。执行从 `START` 激活 `planner` 开始。节点产生状态更新，条件路由读取包含该节点更新的状态并选择后继节点。普通边直接指定下一步。`reporter → END` 结束运行。LangGraph 按 super-step 调度，本图在一条路径上顺序执行，每个阶段至多有一个业务节点获得调度。 [官方 Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)

| 条件边的起点 | 路由函数 | 判断 | 返回字符串 | 映射到的节点 |
|---|---|---|---|---|
| `planner` | `after_plan()` | `status == "running"` | `research` | `decide` |
| `planner` | `after_plan()` | 规划阶段受限或失败 | `report` | `reporter` |
| `decide` | `after_decision()` | `status == "running"`，本轮已接受工具请求 | `tool_batch` | `tools` |
| `decide` | `after_decision()` | `research_done`、`limited` 或 `failed` | `report` | `reporter` |

以 `tool_batch` 为例，`after_decision()` 返回的是分支键，`add_conditional_edges()` 在映射里把它解析成注册过的节点名 `tools`。若删除映射，则路由函数需要返回目标节点名。映射仍在时，单独把返回值改成 `tools` 会让它找不到对应的键。`Literal` 标注允许的返回值，执行时的映射由 LangGraph 处理。最终 `completed` 由 Reporter 写入，图按固定边进入 `END`。

## 6. 一次任务的跟踪

任务为“预约系统中，Redis 锁和 MySQL 事务各自解决什么问题？”。原生真实报告 `838ccf1:report.md` 保存了 `completed`、模型 6 次、研究 3 轮、Search 3 次、Fetch 2 次以及来源 `S1`、`S2`。结合当时的代码，可以确定其中 1 次规划、4 次研究决策和 1 次写报告。报告没有保存逐轮的工具请求顺序或消息条数。

当前环境的真实 API 验证见第 9 节。下表来自本次实际执行的 **Mock 节点串测**。它按图定义中的顺序直接调用节点并应用更新，展示从入口数据到终态的关键字段。图本身的调度与合并由 `GraphTests` 单独验收。

| 经过的节点 | 状态 | 模型累计 | 研究轮数 | Search / Fetch | 消息数 | 来源 / 路由 |
|---|---|---:|---:|---|---:|---|
| START 输入 | running | 0 | 0 | 0 / 0 | 0 | 初始化 |
| planner | running | 1 | 0 | 0 / 0 | 2 | 写入计划，返回 `research` |
| decide | running | 2 | 0 | 0 / 0 | 3 | 接受 `call_search`，返回 `tool_batch` |
| tools | running | 2 | 1 | 1 / 0 | 4 | Search 只返回候选网页 |
| decide | running | 3 | 1 | 1 / 0 | 5 | 继续研究，接受 `call_fetch` |
| tools | running | 3 | 2 | 1 / 1 | 6 | 正文入库到 State，分配 `S1` |
| decide | running | 4 | 2 | 1 / 1 | 7 | 接受同 URL 复读和一个新 URL |
| tools | running | 4 | 3 | 1 / 3 | 9 | 两条回复引用 `S1`、`S2`，证据共两条 |
| decide | research_done | 5 | 3 | 1 / 3 | 10 | 模型返回总结，已有正文，返回 `report` |
| reporter | completed | 6 | 3 | 1 / 3 | 10 | 输出引用 `[S1][S2]` 的报告 |
| END | completed | 6 | 3 | 1 / 3 | 10 | 图定义的终点 |

`test_agent.py::GraphTests.test_graph_search_fetch_and_report_without_duplicate_state` 使用 `stream_mode="updates"` 检查这条路径的节点顺序，另外从 Mock Chat 读取实收历史，核对 tool ID、消息条数、最终来源与预算。用真实客户端追踪时可对同一入口状态调用 `build_graph().stream(vars(state), stream_mode="values")`，打印状态、计数、消息数与来源 ID 即可，避免转储网页正文或模型完整输入。每次 stream 都会重新运行任务并消耗配额。

## 7. Function Calling 的实际链路

1. `decide_node()` 把包含 `TOOLS` 的请求交给 `call_llm()`。`model_client.chat()` 继续调用原来的 DeepSeek 接口。
2. DeepSeek 的 assistant 消息携带 `tool_calls`。节点检查结束原因、调用 ID 和预算。通过后，整条 assistant 消息写回 State。缺失或重复的批内 ID 会使研究进入失败报告，避免产生无法关联的工具回复。
3. `tools_node()` 从最近一条 assistant 消息取得整批工具请求，逐条调用 `execute_tool()`。这一层解析 JSON 参数、校验字段名和值类型、执行 Search/Fetch 并处理业务异常。有效 Fetch 按 URL 登记证据和来源编号。
4. 每个请求都对应一条 `role="tool"` 的回传消息。原始 `id` 复制为 `tool_call_id`，内容是工具结果或错误的 JSON。通过 `tools → decide` 回边，下一次模型输入包含完整的 assistant/tool 消息对。

工具异常仍可恢复。例如 Fetch 超时会耗用一次 Fetch 配额，错误会用相同 ID 交给模型，模型可以继续找其他来源。若有效证据始终为空，模型选择停止时进入本地受限报告。

## 8. 全局预算与异常退出

| 预算 | 原生核验 | 迁移后执行位置 |
|---|---:|---|
| 研究轮数 | 5 | `decide_node()` 在接受工具批之前检查，`tools_node()` 在批结束时加一 |
| 全局模型次数 | 8 | `budget.call_llm()` 在底层 `chat()` 前强制检查 |
| Search | 4 | `execute_tool()` 在真实调用前检查 |
| Fetch | 6 | `execute_tool()` 在真实调用前检查 |
| 工具总调用 | 10 | `decide_node()` 检查已尝试的 Search 和 Fetch 加本批请求数是否超限 |

Planner 通常消耗第 1 次。决策节点最多使用全局计数到 7，给正常 Reporter 留第 8 次。因此默认配置下，第一轮决策前提示还可进行 6 次决策。研究用完最后一次模型机会时，模型仍可利用现有证据输出总结。如果它此时又要求工具，则拒绝该批，因为后续已无决策配额来消化结果。动态提示还展示剩余工具总预算、分工具额度、轮数和已有证据数。

`generate_report()` 只在收到 `research_done` 时请求模型。`limited` 和 `failed` 直接拼接 Markdown，保留证据摘录、来源列表和运行计数。Reporter 自己遇到预算拒绝、超时或输出不完整时也回退到本地报告。`call_llm()` 在实际请求前增加累计值，因此失败请求也记一次。LangGraph 自身的 `recursion_limit` 限制 super-step，用于防止图失控，它独立于项目的模型和工具预算。 [官方 Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)

## 9. 依赖、测试及运行

官方 Graph API 支持 dataclass 状态，所选 `langgraph==1.2.25` 在 PyPI 上声明 Python 3.10 及以上。WSL 项目虚拟环境为 Python 3.12，已在其中核对到 `httpx==0.29.0`、`python-dotenv==1.2.4`。节点测试实际使用宿主 Windows Python 3.12.10 和这两项依赖。LangGraph 固定版本仍待在项目环境安装验证。 [LangGraph PyPI](https://pypi.org/project/langgraph/)

| 验证项 | 实际结果 |
|---|---|
| 10 项节点级 Mock | 全部通过。覆盖正常规划、错误规划、本轮提示、总预算强制检查、轮数与总工具上限、独立工具预算、非法参数和 ID、证据编号、模型及 Reporter 异常 |
| Mock 节点串测 | 通过。模型 6 次、Search 1 次、Fetch 3 次、3 轮、10 条消息、2 条证据 |
| 3 项 LangGraph 图级 Mock | 跳过。当前环境缺少 LangGraph，包索引请求在代理连接阶段失败，尚未验证真实图框架中的节点调度及状态合并 |
| 真实 Planner 请求 | 尝试 1 次，成功 0 次。原有 HTTP 封装返回网络请求失败，异常链为 `RuntimeError → ConnectError → ConnectError`，未拿到响应。Search 和 Fetch 均为 0 次。 |
| 迁移后真实图全链路 | 未执行。没有图级实测的 START 到 END 轨迹 |
| 静态核验 | 11 个 Python 文件编译检查通过，`git diff --check` 通过 |

WSL 原目录可读写，但当前会话启动 `wsl.exe` 返回 `Wsl/E_ACCESSDENIED`。Windows 侧依赖下载的详细日志显示代理连接失败，错误为 `WinError 10013`。节点级测试直接读取原目录源码运行。验收未改写仓库原有的 `report.md`，未自动提交或推送。

在 WSL 终端中执行以下三条命令安装、验收并运行。最后一条会更新当前目录的 `report.md`。

```bash
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v -b test_agent
.venv/bin/python agent.py
```

## 10. LangGraph 的职责与项目的取舍

| LangGraph 提供 | 由本项目实现 |
|---|---|
| 编译 StateGraph 并调度节点与边 | 规划 JSON 格式、有效终止规则和研究提示词 |
| 按状态通道应用节点更新 | 保证原生字典消息协议完整、校验 tool ID |
| 固定边、条件路由和回边 | 总配额、分工具上限、证据去重及编号 |
| `invoke()`、`stream()` | DeepSeek 请求、工具 HTTP 封装、业务异常和 Markdown 格式 |

选择 dataclass 与整列表覆盖，让已有函数继续读写熟悉的字段。工具批保持顺序处理，单个批次只有一处更新证据与计数，也让 `S1`、`S2` 按首次成功写入的顺序稳定分配。实际资料是否完全覆盖计划仍由模型判断，代码只要求至少有一条正文证据才进入正常报告。来源去重按原始 URL 字符串，当前行为会为带不同参数的同一网页保留不同条目。真实工具服务的请求、响应和引用链路仍待安装依赖后验收。

## 11. 十道面试题与参考答案

1. **原生循环迁移到了哪里？** `decide → tools → decide` 承担跨轮循环。工具节点内部的 `for` 负责同一轮请求的批处理。
2. **为什么使用 dataclass 作为 State schema？** 原有 Planner、预算和 Reporter 都接收 `ResearchState`。复用类型可保留字段和默认值，节点边界通过返回字段更新配合 LangGraph。
3. **字段什么时候覆盖，什么时候追加？** 图状态字段默认覆盖。代码先构造包含旧历史与新增消息的新列表，再交给图覆盖 `messages`。带 reducer 的字段会按 reducer 定义合并。
4. **为什么不直接更新传入的 State？** 节点明确返回更新字段，图以这些返回值提交状态。先复制本地对象可让原业务函数继续工作，也避免共享列表被提前修改。
5. **`tool_batch` 与 `tools` 有什么关系？** 前者是 `after_decision()` 返回的分支键，后者是已注册的节点名。显式映射决定连接的目标。
6. **怎么证明模型至多调用 8 次？** Planner、Decide 和 Reporter 都走 `call_llm()`，共同使用 `llm_calls`，调用前比较总上限。Decide 还传入更严格的上限，给 Reporter 留一次。
7. **为什么研究轮数和模型调用数不同？** 一轮指执行一整批工具。模型调用还包括规划、最终研究总结和正式报告，失败请求也计入模型次数。
8. **如何保证工具回复能被模型关联？** 保留原始 assistant 工具调用消息，每个请求的 ID 原样写到对应的 `tool_call_id`。一批 tool 回复完整入历史后才回到 `decide`。
9. **Fetch 失败时图如何走？** 工具节点将异常转成带 ID 的错误回复。如果还有研究机会，模型可以根据回包继续决策。进入 `limited` 或 `failed` 后由 Reporter 本地输出。
10. **怎么测出 LangGraph 合并导致的重复？** 使用预编排的模型响应驱动真实图，检查后续模型收到的 role 序列、ID、条数、瞬时提示出现次数，以及 Reporter 收到的去重证据和最终计数。

## 12. 三个建议亲手读和手写的函数

1. **`agent.py:build_graph()`**。先画出两条条件边，再默写节点注册和映射。手动推一遍 Planner 失败与工具循环的分支。
2. **`agent.py:decide_node()`**。先手写模型调用前的检查，再按最终回答、工具请求与异常拆出返回值。用 `llm_calls=6` 演算模型这次请求工具和输出总结时的不同结果。
3. **`agent.py:tools_node()`**。拿两条指向同一 URL 且 ID 不同的 Fetch 练习。用现有 `execute_tool()` 调度，写出如何得到两条有独立 ID 的回复、两次 Fetch 计数和一条证据。
