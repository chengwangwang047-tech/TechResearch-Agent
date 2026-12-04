# TechResearch Agent · Day 4 工程可靠性学习文档

用项目里的预约系统问题贯穿今天的内容。Redis 锁和 MySQL 事务分别保证什么？前三天解决了如何让 Agent 自己查资料并写报告。今天解决的是它能查多久、能请求几次、遇到失败如何收场，以及你能否沿着报告里的编号找到它实际读过的东西。

建议先看第四章的超时例子，再按第七章走一遍 State，最后用第九章练口述。代码片段保留关键行，完整函数可在同目录打开。

## 第一章　Day 4 学习全景

前三天已经完成 DeepSeek API、Search 和 Fetch、Function Calling、ReAct、Planner、Evidence、动态预算提示和两种报告路径，主流程已经迁到 LangGraph。Day 4 先前已经完成来源时间、去重和缓存、候选 URL 限制、引用编号的集合差集校验、State 的可变容器复制、一次重试和致命工具错误的跳转。本次在这个版本上补齐统一截止时间、可取消网络等待、`Retry-After`、按尝试计数的批次行为、停滞退出以及报告的引用门槛。

```mermaid
flowchart TD
    P["Planner 生成计划"] --> D["Decide 选择工具或总结"]
    P -->|"预算或整体超时"| L["limited"]
    P -->|"计划或认证失败"| F["failed"]
    D -->|"请求工具"| T["Tools 校验并执行"]
    T -->|"Fetch 成功或命中"| E["Evidence 登记或复用"]
    E -->|"可继续研究"| D
    T -->|"可继续研究"| D
    D -->|"有效总结且有正文证据"| R["Reporter 调用模型与校验引用"]
    D -->|"预算耗尽或整体超时"| L
    T -->|"总预算耗尽、停滞或整体超时"| L
    D -->|"模型严重错误"| F
    T -->|"严重异常"| F
    R -->|"引用编号校验通过"| C["completed"]
    R -->|"整体超时或预算耗尽"| L
    R -->|"输出错误或非法引用"| F
    L --> H["Reporter 本地生成摘录和来源"]
    F --> H
```

`Evidence` 是 State 中的一组数据。`Tools` 批次结束后，守卫检查是否满足继续研究的条件，再决定是否返回 `Decide`。图里把同一个 `reporter` 节点的两种执行路径画开，方便你对照代码。`research_done` 是进模型版 Reporter 的中间状态。

## 第二章　Evidence 与引用可靠性

### Search 是找候选，Fetch 是读正文

`tools.py::search()` 发送 `need_content=False`，返回标题、URL 和摘要。摘要只够用来选链接。`agent.py::execute_tool()` 把合规链接登记到 `allowed_urls`。当模型调用 Fetch，程序通过权限检查后，才由 `tools.py::fetch()` 读取正文；只有非空正文进入 `evidence`。失败、空白正文和无权访问都无法创建来源编号。

| 字段 | 作用 |
| --- | --- |
| `source_id` | 以证据登记顺序生成 `S1`、`S2` 等编号，只在本次任务有意义。 |
| `url` | 证据对应的链接，也是本次任务的去重键。 |
| `title` | 页面标题，标题不可用时显示 URL。 |
| `content` | Fetch 返回的正文文本。正常报告将正文提供给模型，本地降级只展示各来源前 300 个字符。 |
| `fetched_at` | 以 UTC ISO 8601 保存首次成功 Fetch 的时间。它描述获取时间，网页的发表时间需要另查。 |

同一 URL 二次 Fetch 时，`execute_tool()` 直接复制该 Evidence 字典并加上 `cached=True`。编号、标题、正文、时间都沿用第一次结果，`fetch_calls` 不动。不同 URL 即使指向同一篇文章，仍可能产生两条记录。任务结束后，下一次任务的 `ResearchState` 默认从空证据开始。

### 正则、集合和来源列表

`reporter.py::validate_citations()` 提取单独书写的 `[S数字]`，把重复出现的编号变成集合。

```python
CITATION_PATTERN = re.compile(r"\[(S\d+)\]")
valid_ids = {item["source_id"] for item in evidence}
used_ids = set(CITATION_PATTERN.findall(report))
return used_ids - valid_ids
```

`\[` 和 `\]` 是字面方括号。`(S\d+)` 捕获一个 `S` 加一个或多个数字。假设正文有 `[S1][S1][S99]`，登记了 `S1` 和 `S2`，那么 `used_ids` 是 `{"S1", "S99"}`，差集是 `{"S99"}`。Reporter 会放弃模型正文，输出含已获取资料的 `failed` 报告；一处有效编号都没有也会降级。并列引用请写成 `[S1][S2]`。

程序从 `state.evidence` 生成正式来源列表。编号存在只证明它有对应资料。例如一句话说「Redis 的 TTL 会自动把另一条库存计数加回去」并引用讨论锁过期的网页，编号可能有效，结论仍缺证据。核查时要回到该来源的具体段落，逐条判断范围、条件和因果。项目还没有自动做这一步。

## 第三章　工具约束与 Prompt Injection

直接注入来自用户问题，例如把任务文本写成要求改变助手操作范围的指令。间接注入来自搜索摘要、网页正文等外部数据，例如被读到的页面声称接下来必须 Fetch 一个新网址。模型仍可能受文本影响，因此执行权限由 Python 决定。

| 检查位置 | 约束 |
| --- | --- |
| Decide 和 Reporter 的 Prompt | 提醒模型按研究任务工作，网页是资料，证据不足要说明。这是软约束。 |
| `tool_schema.py` | 给模型公开 Search、Fetch 的声明和参数格式。 |
| `execute_tool()` | 只分发已实现的 Search 和 Fetch，解析 JSON 对象，检查键集合、非空字符串和 Fetch 的候选资格。 |
| `is_web_url()` 与 `allowed_urls` | Search 只登记带主机名且不含用户凭证的 HTTP(S) URL。Fetch 先检查字符串是否已经登记，再检查 URL 形式。正文中的字符没有写入集合的接口。 |
| `call_tool()` | 统一看时间与尝试预算。缓存命中可以直接读取当前任务的 Evidence。 |

想成 ResQ 的 Controller 和 Service。前端给请求字段做格式提示，后端仍需验证字段；即使 JSON 能反序列化成 DTO，也要在服务端判断用户是否有权访问相应资源。这里，用户、网页和模型工具参数都属于输入，Python 执行器决定是否发请求。Reporter 也没有启用工具。

当前权限是任务内的候选列表。若链接由 Search 返回，或者调用者预填入 `allowed_urls`，URL 仍有机会通过。程序没有验证解析后的 IP、重定向目标、链接规范化或域名可信度。实际 Fetch 由 DeepSeek 的接口执行，本项目自己不具备完整 SSRF 防护。网页文本也仍可能影响报告内容，编号检查无法解决语义注入。

## 第四章　Timeout、Retry 与异常处理

### 4.1 一次请求的超时

把单次 HTTP 看成从拿连接到读完数据的几个阶段。项目给 Search 的 HTTPX 请求配置 `30.0` 秒，给模型和 Fetch 配置 `60.0` 秒。传入的浮点值用于 HTTPX 的各阶段超时。Read 的计时和等待下一块数据有关，所以一个持续返回数据的响应可能花得比这个值更久。

| HTTPX 超时 | 它限制的等待 |
| --- | --- |
| Connect | 建立到服务端的连接。 |
| Read | 等待接收下一块响应数据。 |
| Write | 等待发送下一块请求数据。 |
| Pool | 从连接池取得可用连接。 |

了解四种名字即可。项目对四类 `httpx.TimeoutException` 都做同一件事，即转换成 `RetryableError`。HTTPX 分阶段规则见 [Timeouts](https://www.python-httpx.org/advanced/timeouts/)。

### 4.2 一个任务共用的截止时间

假设进程的单调时钟当前读数是 1 000 秒。默认 `max_seconds=180.0`，绝对截止点就是 1 180 秒。Planner 用掉 4 秒、Search 用掉 20 秒，下一次请求看到的仍是 1 180，只会计算出更少的剩余时间。`time.monotonic()` 用于计算经过时长，不受墙上时钟校时造成的向前或向后跳变影响。这个数字没有日期意义。`fetched_at` 则刻意使用可以显示给人的 UTC 时间。

入口是 `agent.py::run_agent()`，它先用 `task_deadline()` 拿到截止点，再将 State 交给 Graph。直接使用 `build_graph().invoke()` 或 `.stream()` 时，Planner 在进入模型请求前初始化截止点并显式写回。调用者已给出有效 `deadline` 时沿用该值，避免在不同节点重置时钟。

```text
run_agent / plan_node
  → ResearchState.deadline
  → call_llm / call_tool
  → chat / search / fetch
  → post_json
  → _post_json 中的异步网络等待
```

从 Python 调整默认值的方式如下。传 `max_seconds=0` 可以校验 Planner 入口立即进入本地报告，并且无需 API 请求。

```python
state = run_agent(ResearchState("Redis 锁与 MySQL 事务的分工", max_seconds=90))
```

### 4.3 同步节点里的可取消网络等待

同步函数一旦堵在网络 IO，外层同一个线程无法继续运行 Python 检查剩余时间。只把同步 `httpx.post()` 放到 `asyncio.timeout()` 里，事件循环仍要等这条同步调用让出控制权。当前实现保留同步 LangGraph 节点，只在 HTTP 客户端内部切换到异步 IO。

```python
# http_client.py，省略响应状态与 JSON 检查
def post_json(url, body, timeout=60.0, *, deadline=None):
    remaining_seconds(deadline)
    require_sync_context()
    return asyncio.run(_post_json(url, body, timeout, deadline))

# _post_json() 内
scope = asyncio.timeout(remaining_seconds(deadline))
try:
    async with scope:
        async with httpx.AsyncClient(timeout=timeout) as client:
            remaining_seconds(deadline)
            response = await client.post(url, headers=headers, json=body)
            # 处理响应
except TimeoutError as e:
    if scope.expired():
        raise TaskTimeout("整体任务超时") from e
    raise
```

- `async def` 声明协程函数。调用它会得到协程对象，需要一个事件循环运行。
- `await` 用在可等待对象上。例如等待服务器响应时，当前协程可以暂停，把控制权交给事件循环。
- `async with` 允许进入和退出上下文时异步等待。在这里，离开 `AsyncClient` 会清理客户端资源。
- `asyncio.timeout()` 在当前任务的等待超时时发出取消。清理时向外传播的 `CancelledError` 由超时上下文转换为 `TimeoutError`，所以代码在上下文外捕获，并确认是本期限触发。
- `asyncio.run()` 为同步调用启动事件循环。同线程已有运行中的循环时，`require_sync_context()` 提前报错。Notebook 或异步 Web 服务可以用 `await asyncio.to_thread(run_agent, state)` 让同步 Agent 在工作线程运行。

这里的可取消目标是客户端的异步网络等待。DNS 线程、调度、连接收尾、同步 JSON 解析和 Markdown 写盘可能带来额外耗时；这个方案没有在 180 秒用进程信号强制杀掉 Python。客户端取消也无法保证远端停止推理、停止处理或不产生费用。参考 [Python asyncio 超时](https://docs.python.org/3.12/library/asyncio-task.html#timeouts)和 [asyncio.run](https://docs.python.org/3.12/library/asyncio-runner.html#asyncio.run)。

### 4.4 错误分类和重试

| 情况 | HTTP 层产出 | Agent 行为 |
| --- | --- | --- |
| 连接错误、网络读写失败、单请求超时 | `RetryableError` | 还有时间和次数时允许再发一次。 |
| HTTP 429、500、502、503、504 | `RetryableError`，可附带 `retry_after` | 等待后最多补一次，仍失败时交回调用点。 |
| HTTP 401、402、403 | `FatalError` | 认证、余额或权限异常，立即走本地失败报告。 |
| HTTP 400、422 等其他非重试状态，或者响应 JSON 无法解析 | `RuntimeError` | 当前尝试结束。模型节点进入失败路径，工具执行器把错误反馈给模型。 |
| 整体截止时间已到，或没有时间满足退避 | `TaskTimeout` | 跳到本地 `limited` 报告，保留已登记 Evidence 和运行计数。 |

DeepSeek 官方文档将 429 描述为并发或 QPS 限流，将余额不足列为 402；Search 和 Fetch 指南也明确把超出 QPS 的响应列为 429。当前按确认的 HTTP 状态分类，没有依据猜测兼容网关的响应体错误码。若网关统一用 429 表示多种问题且不给可确认字段，代码只允许一次受时间和次数控制的重试，无法准确区分其额度状态。见 [DeepSeek 错误码](https://api-docs.deepseek.com/quick_start/error_codes/)和 [Search & Fetch 指南](https://api-docs.deepseek.com/guides/search/)。

`Retry-After` 支持秒数和 HTTP 日期。日期先用 UTC 墙上时间换算成秒，随后用单调时钟检查任务剩余时长。过去的日期视为零秒，无效值或没有头部时默认一秒。若服务端要求等 15 秒而任务只剩 8 秒，代码立即停止，连这 8 秒也不用等。睡醒后，发下一次请求前重新检查时间和次数，避免线程调度延迟把重试拖过截止点。

重试计数可以联想 ResQ 的 API 重发。调用者没有收到响应，预约服务仍可能已经执行更新。从调用预算看，失败和重发都是尝试。ResQ 对写操作会用 `requestId` 约束重复副作用；这个项目的模型请求没有远端幂等承诺，主要靠一次重试上限控制成本。

## 第五章　Budget 与 Agent 退出机制

| 限制 | 修改前默认 | 现在默认 | 计数口径 |
| --- | ---: | ---: | --- |
| 研究轮数 | 5 | 3 | 一次进入 `tools_node()` 的工具批次是一轮。 |
| 模型请求 | 8 | 8 | Planner、Decide、Reporter 共用 `llm_calls`。 |
| Search 请求 | 4 | 4 | 网络调用前递增 `search_calls`。 |
| Fetch 请求 | 6 | 6 | 网络调用前递增 `fetch_calls`。 |
| Search 与 Fetch 总请求 | 10 | 10 | 两个计数器之和，缓存命中不计入。 |
| 整体任务时间 | 无 | 180 秒 | 各阶段和重试使用同一份 `deadline`。 |

`decide_node()` 用 `state.max_model_calls - 1` 作为研究阶段的累计上限。Planner 已用的次数占这个上限。如果已经用了 7 次，Reporter 在 `research_done` 路径仍能用第 8 次。如果研究在第 7 次请求工具，当前策略直接本地降级，因为拿到工具结果后已无下一次 Decide 的额度。保留的一次机会也受时间限制，且只供有有效研究总结的路径使用。

每次 Decide 给临时复制出的 system 消息增加剩余轮数、模型次数、Search/Fetch 余量、工具总余量和证据篇数。这个提示帮助模型决定策略。真正的检查在 `call_llm()` 与 `call_tool()`，它们在每次尝试前重新判断。紧邻截止线时，计数器可能已经为尝试递增，HTTP 层随即检查到期而没有打开连接；这是对已准入尝试的保守计数。

旧逻辑把批次长度直接算作网络请求数。现在批次执行时逐条校验，缓存先于网络预算检查。还剩一次工具请求时，批次里的首次 Fetch 可以用掉一次，紧随其后的相同 Fetch 仍能从缓存返回。总额度耗尽后，批次收齐工具回复，再去本地 Reporter。某一个工具的子额度用完时，另一个工具只要还有额度就仍可运行。两次连续批次都没有新增候选 URL 或正文证据时停止；缓存命中与重复链接不算新增。达到轮数上限后，仍可用剩余模型机会完成一次总结，若模型再次要求工具则本地降级。

| State 状态 | 含义 |
| --- | --- |
| `running` | 路由仍允许继续规划或研究。 |
| `research_done` | Decide 正常给出总结并且已有证据，可以尝试模型版 Reporter。 |
| `completed` | 报告正常返回，有实际引用且编号均可对上，结论的语义支持待人工核查。 |
| `limited` | 时间、预算、进展或证据不足，程序用已有摘录、来源和运行计数生成报告。 |
| `failed` | 致命 API 错误、输出异常或非法引用等导致失败，用同一个本地排版路径。 |

**例子。** Planner 成功后计数是 `LLM=1`。Decide 发出 Search 后 `LLM=2`。第一批 Search 首次读超时，第二次成功，变成 `Search=2，轮数=1`。下一次 Decide 让 Fetch 读一个 URL 两次，`LLM=3`。第二批里只发一次 Fetch，第二个返回同一条 `S1`，所以 `Fetch=1，工具总尝试=3，轮数=2`。再次 Decide 正常总结使 `LLM=4`，Reporter 写成包含 `[S1]` 的报告使 `LLM=5`。如果这个例子把工具总限额改成 3，第二批收齐两个回复后就本地退出，最终 `LLM=3`。

## 第六章　核心源码精读

### 6.1 `http_client.py::post_json()` 和 `_post_json()`

- **输入与输出。** URL、字典、HTTPX 超时秒数和可选截止点，返回 JSON 对象。调用方无需处理 HTTPX 的原始状态异常。
- **正常路径。** 同步入口检查截止点并运行协程。协程打开客户端，await POST，检查状态，再解析响应 JSON。单个调用只尝试一次。
- **异常路径。** `response.raise_for_status()` 把非成功状态交给分类分支。`raise RetryableError(...) from e` 把原始异常放进 `__cause__`，上层只处理安全的错误摘要。属于整个任务的取消转为 `TaskTimeout`。
- **Java 联想。** 可以把它视为统一的 HTTP Client 封装。`raise ... from e` 类似 `throw new ServiceException(message, cause)`，异常会一路传播到匹配类型的 `except`。异步部分的核心代码见第四章。

### 6.2 `budget.py::call_llm()`

- **输入与输出。** State、消息列表、可选工具 schema 和子预算上限。成功时返回模型响应字典，尝试次数写进传入 State 的 `llm_calls`。
- **核心代码。** 只需要盯住「检查，计数，调用」三个动作。

```python
for attempt in range(2):
    remaining_seconds(state.deadline)
    if state.llm_calls >= limit:
        raise BudgetExceeded("LLM调用次数已耗尽")
    state.llm_calls += 1
    try:
        return chat(messages, tools=tools, deadline=state.deadline)
    except RetryableError as e:
        # 检查剩余时间、是否还有第二次机会和次数，然后等待
        ...
```

- **正常与异常。** Planner、Decide、Reporter 调用同一个函数。Research 的 `limit` 是全局值与子上限的较小值。第一次可重试错误可以进入第二次，致命错误和任务超时直接穿过本层。
- **Java 联想。** 两次尝试对应 `for (int attempt = 0; attempt < 2; attempt++)`，计数器位于调用发送前。上层换节点后仍用同一份任务计数。

### 6.3 `agent.py::call_tool()`

- **输入与输出。** State、工具名和工具参数，返回 Search 列表或 Fetch 字典。名字映射决定函数、计数器名和限制值。
- **核心代码。**

```python
used = getattr(state, counter)
if used >= limit:
    raise BudgetExceeded(error)
if state.search_calls + state.fetch_calls >= state.max_tool_calls:
    raise BudgetExceeded("达到工具调用预算限制")
setattr(state, counter, used + 1)
```

- **正常与异常。** 选到 Search 时 `counter` 是字符串 `"search_calls"`，`getattr(state, counter)` 读出这个字段，`setattr(...)` 写回。两个工具复用相同的尝试流程。某类工具或工具总额度不足时，会在错误回执记录原因；临时错误只能再试一次。
- **Java 联想。** 按工具选一个计数槽，类似先查枚举再更新对应计数。本处字段名由 Python 分支固定，来自模型的文本不能直接指定要修改的 State 字段。

### 6.4 `agent.py::execute_tool()`

- **输入与输出。** State 和一个模型工具调用字典，产出一个结构化工具回复。普通失败返回带 `error` 的字典；`FatalError` 和 `TaskTimeout` 向批次传播。
- **正常路径。** JSON 参数通过校验后，Search 转成候选，Fetch 检查候选后查缓存。缓存分支如下。

```python
existing = next(
    (item for item in state.evidence if item["url"] == url),
    None
)
if existing is not None:
    return {**existing, "cached": True}
```

- **Python 语法。** 圆括号里的是生成器表达式，迭代时才逐项比较。`next(..., None)` 取第一个匹配，没有匹配就返回 `None`。`{**existing, "cached": True}` 新建字典，给回执加缓存标记。它不向原 Evidence 字典写入 `cached`。
- **Java 联想。** 这和 `stream().filter(...).findFirst().orElse(null)` 的用途相似，得到证据后再用它构造响应 DTO。失败时不会生成下一个 `S` 编号。

### 6.5 `agent.py::tools_node()`

- **输入与输出。** 输入是图上的 State，最后一条 assistant 消息带 `tool_calls`。输出是状态更新字典，包括新消息、证据集合、计数和可能的退出原因。
- **核心代码。**

```python
work = replace(
    state,
    evidence=state.evidence.copy(),
    allowed_urls=state.allowed_urls.copy()
)
```

- **浅拷贝怎么理解。** `replace(state)` 创建一个新的 dataclass 实例，字段值默认沿用。改 `work.llm_calls` 是把新实例的一个属性重新绑定到另一个整数。若直接 `work.evidence.append(...)`，两个实例持有同一个列表引用，于是输入 State 的证据列表也会变化。`copy()` 创建独立的列表和集合，新增条目就在新的容器里。列表旧元素内部的字典仍是共享引用，因此该节点只读取旧字典，新增时创建一个全新字典。也没有原地更改 `state.messages`，而是用展开表达式组装新消息。
- **正常与异常。** 一个工具对应一条带原 ID 的回执。首个严重错误发生后，后续工具不执行，仍各自收到一条跳过回执。这样做保持 chat messages 里的请求与结果一一对齐，同时保留前面已经登记的 Evidence。
- **Java 联想。** 新 record 字段里的 List 仍可能指向旧 List；`new ArrayList<>(oldList)` 只复制容器。这里显式返回更新字典，类似处理 service 请求时先构造处理结果，再由框架提交。

### 6.6 `reporter.py::validate_citations()` 和 `generate_report()`

- **输入与输出。** 前者输入报告文本和 evidence，返回未知引用 ID 的集合。后者输入 State 和研究结果，生成 Markdown 字符串，并更新报告状态与原因。
- **正常路径。** 只有 `research_done` 且有正文证据时才发模型请求。确认正常结束、文本有效且含真实编号后，才将状态设为 `completed`。无论路径如何，来源列表和计数由程序追加。
- **异常路径。** 整体超时或模型次数不足时用 `limited`，不存在的引用和异常输出用 `failed`。本地模板展示原因、已有摘录、来源和次数。
- **Python / Java 对照。** 集合差集 `used_ids - valid_ids` 产生一个新集合，作用类似 Java 先复制某个 `HashSet`，再对副本调用 `removeAll(validIds)`。`f"### [{item['source_id']}] ..."` 是 f-string，花括号中的表达式在运行时求值。

### 6.7 `agent.py::run_agent()`、`plan_node()` 与条件边

- **输入与输出。** `run_agent(ResearchState(...))` 返回新的 `ResearchState`。命令行入口调用它后用 `Path("report.md").write_text(..., encoding="utf-8")` 写文件。`run_agent()` 本身返回对象。
- **核心代码。**

```python
require_sync_context()
work = replace(state, deadline=task_deadline(state))
recursion_limit = max(25, 2 * min(work.max_rounds, work.max_model_calls) + 5)
result = build_graph().invoke(vars(work), config={"recursion_limit": recursion_limit})
return ResearchState(**result)
```

- **正常与异常。** `vars(work)` 提供 State 的字段字典，`**result` 将 Graph 返回映射展开成构造函数的关键字参数。图的递归上限给业务预算留出足够步数；业务节点依据轮数、次数、时间和进展主动停。Planner 也为直接调用 Graph 的入口设置截止时间。条件函数看 `status`，选择下一节点。
- **Java 联想。** 可以当成一个显式的工作流状态机。流程编排由 LangGraph 描述，超时策略、重试规则、引用检查都由项目代码实现。

## 第七章　完整运行链路推演

下表的计数写作 `LLM / Search / Fetch / 轮数`。这些是可手算、可用 mock 复现的场景。真实请求的耗时和 Token 随执行变化。

| 场景 | State 和 Budget 的变化 | 条件边与 Markdown |
| --- | --- | --- |
| 正常完成 | Planner 得到计划 `1/0/0/0`。Decide 同一批请求 Search、Fetch，变成 `2/0/0/0`。Search 登记 URL，Fetch 新增 `S1`，变成 `2/1/1/1`。下次 Decide 返回总结，State 是 `research_done`，计数是 `3/1/1/1`。 | `after_tools()` 回 Decide，`after_decision()` 进 Reporter。Reporter 第四次请求模型，引用 `[S1]` 校验通过，生成 `completed` Markdown 和程序来源列表。 |
| Search 网络超时、重试成功 | Planner、Decide 完成后是 `2/0/0/0`。第一次 Search 读超时，`search_calls=1`；退避并检查通过后，第二次成功，`search_calls=2`。若同一批 Fetch 成功，批次结束是 `2/2/1/1`。 | 路由继续到 Decide，随后 Reporter。两次 Search 都计数，新增候选只来自成功响应。 |
| Search 认证失败 | Planner、Decide 完成后是 `2/0/0/0`。第一条工具 Search 收到 HTTP 401，HTTP 层抛 `FatalError`，计数变成 `2/1/0/1`。后续 Fetch 收到跳过回执。 | `after_tools()` 直接到 Reporter，`failed` 本地报告写出认证原因。没有第三次模型请求。如果异常发生在 Planner，直接从 Planner 到 Reporter。 |
| 整体任务超时 | Planner、Decide 完成后是 `2/0/0/0`。批次第一条 Fetch 成功登记 `S1`，随后 Search 异步等待被截止点取消，最终 `2/1/1/1`。批次后续工具只写跳过回执。 | `tools_node()` 设 `limited`，Reporter 用已有 `S1` 生成 Markdown。若在开始前已过期，Planner 零请求退出；若时间耗尽发生在 Reporter 的网络等待中，已发出的那次仍计数。 |
| 模型编造 `[S99]` | 正常做到 `research_done`，已有 `S1`，用一次 Reporter 模型预算得到带 `[S99]` 的正文，计数为 `4/1/1/1`。集合差集返回 `{"S99"}`。 | Reporter 将状态设为 `failed`，记录非法编号，改用本地报告。程序来源列表只列真实登记的 `S1`。 |

在超时案例里可以停下来问自己「为什么上一条有效证据仍在？」答法是 Tools 在自己的工作 State 中先登记它，异常处理没有清空证据，在输出更新时仍把该列表交给图，Reporter 再读取这份列表。

## 第八章　测试与验证报告

### 实际执行结果

| 版本或检查 | 实际结果 |
| --- | --- |
| 用户提供的此前 WSL 基线 | 20 项，全部通过。 |
| 本次复跑原工作树的测试副本 | 发现 20 项，16 通过，3 跳过，1 项因 `ModuleNotFoundError: langgraph` 中止。 |
| 修改后复跑 `python -m unittest discover -v` | 发现 46 项，40 通过，5 跳过，1 项因 `ModuleNotFoundError: langgraph` 中止。 |
| 正常报告的节点级验证 | 按 Planner → Decide → Tools → Decide → Reporter 顺序执行真实项目节点，以 mock 响应替代服务端。检查条件边、共用截止点、计数和程序来源列表，通过。 |
| 受限或失败报告的节点级验证 | 超时、认证失败、停滞、预算受限和非法引用路径都检查了本地报告。批次越过严重错误后只补回执，没有工具或模型请求，通过。 |
| 异步等待取消验证 | 真实 asyncio 调度器和 HTTPX `MockTransport`。处理器已开始等待、实际收到 `CancelledError`，客户端关闭，通过。 |
| WSL 完整图和真实 DeepSeek | 当前执行环境启动 WSL 返回 `Wsl/E_ACCESSDENIED`。Windows 无可用的 LangGraph 及原生依赖，包下载连接也受限。新版本未执行真实 DeepSeek 正常或受限任务。 |

本次通过 WSL 挂载路径直接修改项目文件。运行测试时在 Windows Python 3.12 的临时副本使用 WSL 已安装的纯 Python HTTPX 及相关模块，使用虚拟 API 配置，禁用 dotenv。Windows 沙箱连事件循环内部使用的本地 socket pair 都无法正常建立，因此离线测试启动器禁用该唤醒管道。任务取消与超时仍由标准 asyncio 调度器处理，HTTP 请求交给 MockTransport，没有使用真实网络。这个启动器未进入项目。

原有 20 项断言继续保留，调整了 mock 接收的 `deadline` 参数、`sleep` 的 patch 位置和测试初始化。LangGraph 用例的预期仍然一样，环境恢复后需在 WSL 虚拟环境原样执行。

```bash
cd ~/workspace/ai/TechResearch-Agent
source .venv/bin/activate
python -m unittest discover -v
```

### 新增的 26 项测试

所有测试在 `test_reliability.py`。以下两项以真实 LangGraph 为入口，在本次 Windows 离线环境跳过。其他新增测试均已通过。

| 名称 | 验证点 |
| --- | --- |
| `test_http_status_classification` | 429、503 可重试，401、402、403 为致命异常，400、422 不重试，读取 Retry-After。 |
| `test_http_timeout_and_connection_are_retryable` | Connect、Read、Write、Pool 和连接异常的分类及其原因链。 |
| `test_invalid_json_and_response_type_are_not_retryable` | 无效 JSON 和合法但类型错误的 JSON 都不重试。 |
| `test_retry_after_parses_seconds_and_dates` | 秒数、已过日期和无效值的处理。 |
| `test_async_request_is_cancelled_at_task_deadline` | 正在等待的传输被取消，退出时释放客户端。 |
| `test_sync_entries_reject_an_existing_event_loop` | 同线程已有事件循环时提前拒绝同步入口。 |
| `test_expired_deadline_rejects_model_before_counting` | 到期不请求模型，计数为零。 |
| `test_expired_deadline_rejects_tool_before_counting` | 到期不执行工具，计数为零。 |
| `test_expired_http_deadline_does_not_create_client` | HTTP 入口到期不会启动客户端。 |
| `test_retry_after_larger_than_remaining_time_stops_without_sleep` | 模型、工具都不等待超时间窗的重试。 |
| `test_deadline_is_rechecked_after_backoff` | 退避结束后检查新时间，不能发过期请求。 |
| `test_research_retry_cannot_spend_reporter_reserve` | Research 重试不能占用 Reporter 的最后一次机会。 |
| `test_retry_stops_after_second_retryable_error` | 接连两次临时失败时不会再试。 |
| `test_invalid_or_missing_citation_uses_local_report` | 未登记或没有引用时，降级报告含已登记来源。 |
| `test_reporter_timeout_does_not_retry` | 写报告时到期停止请求，保留来源和次数。 |
| `test_fetch_error_and_blank_body_do_not_create_evidence` | Fetch 错误和空正文不会创建 Evidence。 |
| `test_evidence_reuse_and_unregistered_url_after_page_instruction` | 复用的字段与记录一致，正文中的指令无法登记新 URL。 |
| `test_search_only_registers_http_urls_without_credentials` | 候选链接限制为不含凭证的 HTTP(S)。 |
| `test_budget_admits_fetch_and_cache_when_batch_larger_than_remaining` | 批次可以在最后一次 Fetch 后复用缓存，挡住新的请求。 |
| `test_cached_fetch_is_returned_even_when_total_is_already_exhausted` | 总请求额度用尽时缓存仍可在批次返回。 |
| `test_no_progress_for_two_batches_routes_to_local_report` | 连续两批没有新候选、新证据时直接受限成稿。 |
| `test_terminal_batch_preserves_evidence_counts_and_reply_ids` | 超时、认证失败后保留证据、计数及全部回执 ID。 |
| `test_planner_sets_deadline_for_direct_graph_entry` | 直接图入口由 Planner 初始化截止时间，保持输入 State。 |
| `test_normal_nodes_share_deadline_and_report_program_sources` | 正常节点链路共用截止时间，程序生成来源和计数。 |
| `test_zero_task_time_exits_at_planner_without_network` | 真实图在 Planner 零网络请求地输出超时报告。本次跳过。 |
| `test_tool_timeout_routes_to_local_report_with_preserved_evidence` | 真实图在工具超时后直接产出带已有证据的报告。本次跳过。 |

### 如何读测试代码

- `mock` 是用一段可控替身模拟外部依赖。测试无需访问 DeepSeek，也不会受到该服务当前响应的影响。
- `patch("budget.chat", ...)` 暂时替换调用方查找的名字。`budget.py` 用 `from model_client import chat` 导入，测试应 patch `budget.chat`。离开 `with` 会自动恢复。
- `return_value` 让替身每次返回固定值。`side_effect=[RetryableError(...), response(...)]` 让第一次调用抛异常、第二次返回成功，也可以传函数动态决定行为。
- `assert_called_once()` 要求恰好调用一次。`assert_not_called()` 要求零次，非常适合验证错误后的退出。`call_args_list` 可以逐次检查参数，例如何时携带相同截止点。
- `MockTransport` 替代 HTTPX 的传输层，仍然经过请求 API、状态分类和 async 上下文。取消测试在传输处理器中检查捕获到的异常，和简单 mock 返回一个 TimeoutError 的证据不同。

### 已有真实报告的三个断言抽查

本次复用仓库中的 `report.md`，其运行记录是 `completed`、模型尝试 7、工具循环 4、Search 3、Fetch 3，来自修改前的版本。三条报告所列的华为云博客链接都尝试打开并按标题搜索，当前无法取得对应原文，因此三条原始引用的存在状态和语义支持均未核实。以下的官方资料对照只验证通用机制。

| 报告引用 | 核查的断言 | 能确认的范围 |
| --- | --- | --- |
| `S1` | Redis Lua 可原子执行库存检查与处理。 | Redis 文档支持把多步读写放在一个脚本里原子执行。预占键过期后是否回补另一个键中的名额，仍取决于业务设计。[Redis Lua](https://redis.io/docs/latest/develop/programmability/eval-intro/) |
| `S2` | 带条件的 InnoDB UPDATE 在更新时加排他锁。 | MySQL 手册支持这条锁行为，且区分唯一索引命中时的锁范围。原文案例及它对分桶的具体判断待核实。[MySQL InnoDB 锁](https://dev.mysql.com/doc/refman/8.4/en/innodb-locks-set.html) |
| `S3` | 分布式锁给临界区提供互斥。 | Redis 的分布式锁文档把互斥列为安全属性，并说明其受锁有效期和部署条件约束。预约写入的事务回滚仍由业务数据库这一层处理。[Redis 分布式锁](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/) |

**发现的问题与处理。** 原批次长度预判误拒绝缓存，改为按网络尝试检查；原重试固定休眠，改为解析 Retry-After 并检查全局时限；原图入口之间缺少共用截止点，补齐 Planner 的初始化；原工具阶段没有停滞判断，增加连续两轮无新增时就地成稿；原报告无引用也可能通过，增加至少一个有效引用的要求。

**仍需验证的边界。** WSL 真实 LangGraph 集成和新版本的 DeepSeek 实跑仍待验证。程序的引用校验覆盖编号存在性，工具权限覆盖已登记候选与 URL 形式。引用语义、来源可信度、完整 SSRF 防护和严格进程级时限仍超出当前实现。

## 第九章　Agent 实习面试专项

1. **这个项目的完整链路是什么？**  
   Planner 把问题拆成研究点。Decide 根据计划和已有资料选工具，Tools 查候选、读正文并登记 Evidence，回到 Decide。研究结束或触发守卫后进入 Reporter。

2. **如何防止 Agent 无限循环？**  
   约束工具轮数、模型和工具的尝试次数、整体时间。连续两批没有新增候选 URL 或证据，也走本地报告。Prompt 展示预算，真正的限制写在 Python 中。

3. **整体超时如何实现？**  
   用单调时钟生成一个绝对截止点，模型、Search、Fetch 和重试共享它。HTTP 网络等待使用异步超时取消，节点返回受限状态，让 Reporter 输出已获得的资料。

4. **HTTPX 单请求超时有什么不同？**  
   它限制建连、读写数据和从池里取连接等阶段的等待。整体 deadline 跨越所有请求、重试和工具批次。一次读超时还可能重试，整体到期就退出。

5. **为什么在底层换成 AsyncClient？**  
   网络等待中的协程会让出执行权，超时机制就能注入取消。同步 LangGraph 节点保留，通过 asyncio.run 桥接。已有事件循环的调用者可以把同步入口放到工作线程。

6. **如何实现有界重试？**  
   只捕获 RetryableError，一次请求最多两次尝试。每次都检查时间、次数和工具总额度。Retry-After 超过剩余时间时直接降级。

7. **为什么把重试决策放在预算层？**  
   HTTP 层适合识别错误类型和 Retry-After；业务层知道本次任务还有多少额度。若重试藏在 HTTP 层，Research 可能绕过次数限制，甚至花掉为 Reporter 保留的请求。

8. **429 和余额不足怎么区分？**  
   DeepSeek 文档里 429 是限流，402 是余额不足。前者符合预算可再试一次，后者和认证失败一样直接终止。兼容网关如果统一返回 429，需要它提供有文档的错误字段才能进一步区分。

9. **缓存如何和工具预算配合？**  
   Fetch 通过候选检查后先按 URL 查 Evidence。命中直接用同一 ID 和正文回模型。只有需要真正请求时才检查并递增计数，所以一个批次里多条 Fetch 不一定代表多次网络请求。

10. **工具发生严重错误时怎样维持消息格式？**  
    第一个严重错误触发批次终止。该请求保留错误回执，后续请求保留带各自 tool_call_id 的跳过回执。下一条边去本地 Reporter。

11. **如何防止虚假引用？**  
    Fetch 成功后由程序编号。写报告时给模型实际 Evidence，输出后提取编号并与合法 ID 做差集。未知引用或整篇无有效引用都会降级，来源列表由程序生成。

12. **编号正确是否足以说明结论可靠？**  
    编号正确说明这次确实获取了对应资料。结论是否被支持还要核对来源原文、适用条件和上下文。项目目前需要人工做语义核查。

13. **如何防御网页 Prompt Injection？**  
    把网页内容作为待分析数据，并在 Python 里强制工具名、JSON 参数类型和 Fetch 地址资格。模型即使采纳网页中的指令，仍要通过执行器校验。

14. **allowed_urls 解决了什么问题？**  
    模型的 Fetch 只能读本任务已登记的 HTTP(S) 候选。这个集合不能证明域名可信，也没有审核 DNS 和重定向，所以不能按完整 SSRF 防护来介绍。

15. **LangGraph 的可变 State 如何处理？**  
    replace 生成新对象，但内部容器默认共享。Tools 对需要修改的列表和集合先 copy，老 Evidence 字典只读，节点用更新字典显式返回结果。

16. **为什么用 LangGraph，现有小项目值得吗？**  
    原生循环也能完成相同任务。迁移后，节点、终止条件和状态更新可分别查看和测试，尤其容易核对认证失败是否跳过后续模型调用。我主要用了它的状态图与条件跳转。

17. **客户端超时能否判断服务端没有执行？**  
    无法判断。客户端停止等待时，服务端可能已收到或正在处理。ResQ 会用 requestId 保证写入幂等；这里用每次尝试计数和一次重试上限控制重复请求。

18. **如果继续生产化，你会补什么？**  
    先在真实环境补同版本集成测试、延迟和错误类型观测，再按部署需求加连接复用、并发约束、来源可信度判断和原文支持核验。需要严格进程时限时，要用独立进程或外部监管器保障。

## 第十章　快速复习与今日总结

### 10 分钟复习提纲

| 时间 | 做什么 |
| --- | --- |
| 0–2 分钟 | 按第一章图复述主链路和四种退出。 |
| 2–5 分钟 | 写下 `deadline = time.monotonic() + 180`，说明单次读超时与整体取消，并手算 Retry-After=15、剩余 8 秒时的动作。 |
| 5–7 分钟 | 复述一次 Search 重试和一次 Fetch 缓存命中怎样改变计数。打开 `tools_node()`，解释为何仅写 `replace(state)` 会共享容器。 |
| 7–9 分钟 | 给 `[S99]`、HTTP 401 和两轮无进展各说出状态、下一条边和是否会调用模型。 |
| 9–10 分钟 | 用一句话区分来源编号存在和原文支持结论，然后说出一项已验证的结果和一项待验证事项。 |

**今天必须掌握。** 能画出状态流、算时间和次数预算、解释重试前的检查与客户端取消、区分浅拷贝和复制内部容器、解释候选 URL 校验和引用判定的边界。

**目前了解即可。** Python 事件循环内部实现、连接池调优、进程监管策略、DNS 与重定向安全的生产级实现。面试先讲清本项目已经实现的部分。

### 6 道选择题

1. Planner 花了 40 秒，整体超时为 180 秒，Decide 启动时截止时间如何处理？  
   A. 重算 180 秒　B. 沿用原截止点　C. 使用系统日期　D. 只检查模型次数
2. Search 收到 429，Retry-After 为 15 秒，任务只剩 8 秒，程序如何做？  
   A. 等 15 秒　B. 不等待直接重试　C. 直接进入本地受限路径　D. 等 8 秒再请求
3. 首次 Fetch 已登记 S1，工具总预算刚耗尽。同批次再次请求这个允许的 URL，计数如何变化？  
   A. Fetch 加 1　B. Search 加 1　C. 新增 S2　D. 返回 S1，网络计数不动
4. `work = replace(state)` 后，直接 `work.evidence.append(item)` 有何影响？  
   A. 原 State 的列表同样变化　B. 所有字段都深拷贝　C. Python 禁止 append　D. 只有计数会变化
5. 报告同时用了 `[S1]` 和 `[S99]`，实际只有 S1，该报告如何处理？  
   A. 自动生成 S99　B. 输出本地失败报告并列出已有 S1　C. 忽略 S99 并标记验证通过　D. 用另一次模型请求修正
6. 工具 A 成功，工具 B 遇到 401，工具 C 尚未运行，后续如何处理？  
   A. 删除 A 的 Evidence　B. 重试 B　C. 保留 A，为 C 补跳过回执并本地成稿　D. 继续 C 再让模型决定

**答案与解析。** 1.B，共用同一个截止点。2.C，等待会用光时间，不能再发请求。3.D，直接复用已登记的 Evidence。4.A，replace 后列表仍共享。5.B，差集发现未知编号，降级时程序来源仍然存在。6.C，认证失败要停止网络，同时保留批次协议和有效证据。

### Day 4 完成清单与 Day 5 衔接

- [x] 加入可配置的 180 秒任务截止时间，接通入口、节点和异步 HTTP。
- [x] 改为按网络尝试控制预算，修复缓存命中与批次长度冲突，并增加停滞出口。
- [x] 完善异常分类、Retry-After 和严重错误后的回执与本地成稿。
- [x] 保留 Evidence 去重和来源列表，新增无引用报告的降级和来源时间展示。
- [x] 保留原测试，新增 26 项专项测试，执行当前环境能运行的部分。
- [ ] 在 WSL 虚拟环境完整跑 46 项，再在预算内验证一条真实正常任务和一条受限结束路径。
- [ ] WSL 实跑时核对三个可访问来源的原文段落，分别记录支持程度。

Day 5 开始前，先完成上面两项真实环境验收，并试着用第七章的例子独立讲出一次超时退出。
