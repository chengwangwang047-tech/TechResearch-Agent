# ResQ 待确认预约超时后的资源状态与候补处理调研报告

## 核心结论

1. **超时后的预约状态**：待确认（PENDING）预约超时后，系统通过 `expireIfPendingAndDue` 仅将“已到期且仍为 PENDING”的预约条件更新为 **EXPIRED**（自动超时），区别于主动取消产生的 CANCELLED [S2]。

2. **资源状态释放**：更新成功后，**在同一个事务内释放 RESERVED 时隙**；若释放失败则抛出异常回滚，事务提交后失效缓存 [S2]。若条件更新影响行数为 0（状态已被其他流程改变），返回 false，**不能释放时隙** [S2][S3]。这表明释放依据的是“本次条件更新是否真正生效”，而非无条件释放。

3. **候补处理**：本次获得的证据显示，现行 `WaitlistService` **未实现取消预约后的自动递补**，不得由 ZSet 数据结构推断已有自动递补逻辑 [S5]。因此，**超时释放时隙后是否触发候补转正，资料不足以证实**。

4. **触发机制**：超时处理由 RabbitMQ TTL 到期转死信队列的消费者与 `ReservationExpirationScheduler` 补偿扫描共同触发，两者均以数据库状态条件约束重复触发；扫描默认首轮等待 10000 毫秒、每轮完成后等待 60000 毫秒，每批最多 100 条 [S1]。

## 技术说明与依据

### 一、资源状态：超时时隙释放的条件性与事务性

| 环节 | 具体行为 | 依据 |
| --- | --- | --- |
| 状态更新条件 | 仅当预约仍为 PENDING 且 `expire_at <= NOW(3)` 时，条件更新为 EXPIRED | [S2][S3] |
| 更新未命中 | 影响行数为 0 时返回 false，**不释放时隙**（避免重复释放或释放已被新预约占用的时隙） | [S2][S3] |
| 释放时隙 | 更新成功后在同一事务内释放 RESERVED 时隙 | [S2] |
| 释放失败 | 抛异常回滚事务 | [S2] |
| 缓存失效 | **事务提交后**失效缓存（注意：这是超时/取消分支的既有描述；不可据此推断确认分支也失效缓存） | [S2] |
| 资源模型 | 按 `resource_slot` 行级状态抢占（`status='RESERVED'` 且 `slot_end > NOW(3)`），非总库存计数 | [S6] |

**事务内与提交后的区分**：超时分支中，“释放 RESERVED 时隙”发生在**同一事务内**，而“失效缓存”发生在**提交后** [S2]。二者不是同一时刻，不应合并表述。另有资料指出缓存与数据库并非原子更新 [S3]。

### 二、候补：已实现范围与处理规则缺口

| 项目 | 证据支持的结论 | 依据 |
| --- | --- | --- |
| 已实现能力 | 加入候补与查询候补排名 | [S5] |
| 入队条件 | 仅允许 `status=RESERVED` 且 `slotEnd` 晚于当前时间的时隙加入候补；AVAILABLE 时隙无需候补 | [S7] |
| 自动递补 | **未实现**取消预约后的自动递补 | [S5] |
| VIP 优先级/多级配额 | 未实现；未找到加权公式的实现证据 | [S5] |
| 超时释放后的候补转正 | **本次获得的证据不足**，无法确认是否存在该链路 | [S5] |

> 说明：入队条件要求时隙处于 RESERVED [S7]，而超时释放会将时隙从 RESERVED 转出 [S2]；两者对候补转正的影响在现有证据中未建立关联，故仅陈述各自事实，不推导因果关系。

### 三、超时阈值（供核实）

- 确认期限由 `confirmTimeoutSeconds` 配置，**默认值 600 秒**，不能视为任意部署的固定值 [S4]。
- 创建预约时 `expireAt = now.plusSeconds(confirmTimeoutSeconds)`，now 截断到秒 [S4]。
- 补偿扫描周期：首轮等待 10000 毫秒，每轮完成后等待 60000 毫秒，每批最多 100 条 [S1]。

## 局限性（资料缺口）

以下内容在本次获得的证据中**未记载，判定为资料不足**，不能据相似操作或其他系统惯例推断：

1. **超时后候补自动转正的规则与优先级**：现行 WaitlistService 未实现自动递补 [S5]，超时释放是否触发任何候补动作无证据。
2. **候补转正的排序/优先级公式**：无实现证据 [S5]。
3. **超时时隙释放后是否立即对候补可见**：无直接原文支持。
4. **确认分支是否同样失效缓存**：现有片段仅描述超时/取消分支的“提交后失效缓存” [S2]，不可外推到确认流程。
5. **消息投递的端到端可靠性**：现有资料明确存在既有可靠性边界，不能宣称端到端消息不丢失 [S3]；RabbitMQ 与补偿扫描共同触发，但扫描仅作补偿，不应扩大为所有 MQ 事件的可靠投递保证 [S3]。
6. **确认竞争的更细边界**：资料指出仍以现有代码和审计记录为准 [S3]。

> 上述缺口仅表示本次获得的证据不足以支撑结论，**不据此断言整个 ResQ 项目或知识库不存在相应实现**。

引用编号已核对。结论是否得到原文支持仍需核查。

## 来源列表

- [S1] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 触发与补偿；Chunk `bdffa54781d230cbcaeea19c2081090725c9e6c74f7d08696eb3427fd1767c7b`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:44:55.643095+00:00）

  原文快照："RabbitMQ TTL 到期转死信队列，消费者调用超时业务；ReservationExpirationScheduler 默认每轮完成后等待 60000 毫秒扫描，首次默认等待 10000 毫秒，每批最多 100 条。MQ 和补偿扫描都以数据库状态条件约束重复触发。"

- [S2] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 超时取消与主动取消的区别；Chunk `7b7bdb56b0d96b3bd6f356239e971842333fe036527e5f589d5f752ae322ba91`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:44:55.643118+00:00）

  原文快照："自动超时实际状态是 EXPIRED，主动取消是 CANCELLED。expireIfPendingAndDue 仅把到期且仍 PENDING 的预约更新为 EXPIRED。影响行数为 0 时返回 false，不能释放时隙。更新成功后在同一事务释放 RESERVED 时隙；释放失败抛异常回滚，提交后失效缓存。\n主动 cancel 也先校验本人，PENDING -> CANCELLED 成功后才释放时隙，整个方法使用事务。确认后的预约不能按此分支取消。"

- [S3] 本地 `01_预约请求链路.md` — ResQ 预约请求完整处理链路 > 源码依据 1：reservation-flow；Chunk `3e4e9b7286276656e31216e0780a4a0a44015497431d6a0a356674fe871c674d`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:44:55.643122+00:00）

  原文快照："事件监听器负责发送通知和超时消息。当前发送失败存在既有可靠性边界，不能据此宣称端到端消息不丢失。缓存与数据库也不是原子更新。\n\n## 状态变化\n\n| 入口 | 条件与结果 |\n| --- | --- |\n| 创建 | 可预约时隙被抢占后，插入 PENDING |\n| 确认 | 本人、PENDING 且 expire_at > NOW(3)，条件更新为 CONFIRMED |\n| 取消 | 本人、PENDING，条件更新为 CANCELLED，再释放 RESERVED 时隙；整段使用一个事务 |\n| 超时 | PENDING 且 expire_at <= NOW(3)，条件更新为 EXPIRED 并释放时隙 |\n\n重复取消、确认后取消或状态竞争导致条件更新失败，返回 409，不能再次释放新预约占用的时隙。真正的释放失败继续返回安全的 500 并回滚。确认竞争的更详细边界仍以现有代码和审计记录为准。\n\nRabbitMQ 延迟消息与到期扫描共同触发超时处理；扫描用于补偿，不能据此扩大为所有 MQ 事件的可靠投递保证。历史预约会保留，不能通过简单 UNIQUE(slot_id) 限制全部历史。\n\n## 证据与测试\n\n- ReservationHttpContractTest：请求参数与响应契约。\n- ReservationServiceTest：期限、事件、影响行数与异常分支。"

- [S4] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > PENDING 与确认截止时间；Chunk `56d93ae903468845a4c9c4536608a36d217e87d6afc10b8c9171716b44ebb455`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:44:55.671707+00:00）

  原文快照："ReservationService.create 使用同一个截断到秒的 now 创建预约，设置 status=PENDING，expireAt=now.plusSeconds(confirmTimeoutSeconds)。确认期限配置默认值为 600 秒，不能把默认值说成任意部署的固定值。"

- [S5] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 当前范围和信息缺口；Chunk `327defbc4f6c8712cdde430b8e437398ff170515a825af079ae954f928a6be3a`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:44:55.671721+00:00）

  原文快照："当前已实现加入与查询候补排名。现行 WaitlistService 未实现取消预约后的自动递补、VIP 优先级或多级配额。不得由 ZSet 数据结构推出已有自动递补。没有找到“VIP 用户候补是否有优先权及具体加权公式”的实现证据。"

- [S6] 本地 `04_MySQL事务与条件更新.md` — ResQ MySQL 事务、时隙条件更新与状态流转 > 原子抢占时隙；Chunk `3887266dbae5d9cdab3b083660c111b3719e510d591921474414a9d19f9fd357`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:44:57.049338+00:00）

  原文快照："ResQ 按时隙状态抢占资源，不是一个总库存数字。reserveSlotIfAvailable 执行 UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)。影响行数必须等于 1，否则预约冲突。"

- [S7] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 入队条件；Chunk `20313a76d3a8c3b944db7cf717bc07febed10e3be49b138de61b471655757cd0`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:44:57.049350+00:00）

  原文快照："WaitlistService.join 校验 slotId 与 userId 均为正数，查询 MySQL 时隙。只允许 status=RESERVED 且 slotEnd 晚于当前时间的时隙加入候补。不存在时隙抛异常，AVAILABLE 时隙无需候补。"


## 运行记录

- 任务状态：completed
- 模型调用次数：5
- 研究轮数：2
- 搜索次数：0
- 网页读取次数：0
- 本地检索次数：3
- API 返回用量（Embedding 不计入）：[{"call": 1, "usage": {"prompt_tokens": 110, "completion_tokens": 75, "total_tokens": 185, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 110}, "model": "deepseek-flash"}, {"call": 2, "usage": {"prompt_tokens": 762, "completion_tokens": 117, "total_tokens": 879, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 250}, "model": "deepseek-flash"}, {"call": 3, "usage": {"prompt_tokens": 3396, "completion_tokens": 90, "total_tokens": 3486, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 2884}, "model": "deepseek-flash"}, {"call": 4, "usage": {"prompt_tokens": 4565, "completion_tokens": 968, "total_tokens": 5533, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 4053}, "model": "deepseek-flash"}, {"call": 5, "usage": {"prompt_tokens": 3137, "completion_tokens": 1284, "total_tokens": 4421, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 3137}, "model": "deepseek-flash"}]
