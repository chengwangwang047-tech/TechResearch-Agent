# ResQ 普通用户每日成功预约配额 — 技术调研报告

## 核心结论

**本次获得的证据不足以给出 ResQ 普通用户“每天最多成功预约多少次”的具体业务配额。** 现有本地资料中未见按“自然日”统计“成功预约”次数的配额规则；唯一与“用户级配额/限流”相关的是按“自然分钟”计的限流，且它统计的是新预约尝试，并非成功预约次数。[S1]

具体而言：

1. **按次数的用户级限制存在，但窗口是“每分钟”，不是“每天”。** `ReservationRateLimiter` 以用户 ID 与当前自然分钟编号构造键，默认每分钟上限十次，属于自然分钟固定窗口，不是滑动窗口或令牌桶[S1]。该默认值是否被部署覆盖，资料未说明；不能把“默认每分钟十次”当作所有部署的固定值。
2. **该限流的计数对象是“新预约尝试”，不是“成功预约”。** 已完成（幂等）的 MySQL 合法重试在限流前返回，只有新预约尝试才执行限流[S1][S4]。因此无法把它换算为“每天成功预约次数”。
3. **限流可被降级跳过。** 特定 Redis 连接失败或超时跳过本次限流；资料明确不能声称 Redis 故障时仍严格执行分布式配额[S1]。这进一步说明不存在一个可确证的“每天成功预约”硬配额。
4. 关于“确认截止时间默认 600 秒”[S2]、“PENDING 过期与确认的条件更新”[S3]、“时隙 AVAILABLE→RESERVED 条件更新及取消释放”[S5]等资料，均与单次预约的状态流转相关，不构成按天累计的配额规则。

## 技术比较

下表逐项核对证据中出现的“次数/时间窗口”类限制，并标注其是否可支持“普通用户每天成功预约次数”：

| 候选机制/规则 | 统计对象 | 时间窗口 | 数量上限 | 是否可支持“每天成功预约次数” | 证据 |
|---|---|---|---|---|---|
| 用户级固定窗口限流 | 新预约尝试（幂等重试在限流前返回） | 自然分钟（TTL 120 秒，键按分钟编号） | 默认每分钟 10 次 | 否。窗口为分钟、对象为尝试而非成功预约 | [S1][S4] |
| Redis 故障降级 | — | — | 跳过本次限流 | 否。资料明确不能声称故障时严格配额 | [S1] |
| 确认截止时限 | 单次 PENDING 预约 | 默认 600 秒（非任意部署固定值） | 不涉及次数 | 否 | [S2] |
| PENDING 过期 / 确认条件更新 | 单次预约状态 | `expire_at` 相对 `NOW(3)` | 不涉及次数 | 否 | [S3] |
| 时隙条件更新 / 取消释放 | 单次时隙状态 | `slot_end > NOW(3)` | 不涉及次数 | 否 | [S5] |
| 每日成功预约次数配额 | — | 每天 | 未证实 | 未证实（本次证据不足） | 无 |

补充说明：表中的“默认每分钟 10 次”是限流器默认上限；证据未说明该默认值在各部署中是否被覆盖，也未说明是否另存在按天配额。取消操作是否影响任何缓存或配额，证据未记载；不得由其他操作推导其副作用。

## 局限性

- **缺少按天配额规则原文。** 本次获得的本地片段中，没有“普通用户每日成功预约上限”的业务规则、配置键或校验代码。因此“具体业务配额”无法给出，只能表述为：本次证据不足以确证该配额的存在与数值。
- **无法区分“尝试”与“成功”的日累计口径。** 现有资料只描述了分钟级尝试限流，以及单次预约的创建/确认/取消状态流转，没有跨预约的按天成功次数统计[S1][S4]。
- **私有业务规则不能由公开通用做法推断。** 分钟级限流器不蕴含日级配额；通用建议（如“设置每日上限”）不能写成 ResQ 的项目事实。
- **部署差异未记载。** 限流默认值、确认超时默认值是否被环境覆盖，资料未说明[S1][S2]。
- **降级边界明确。** Redis/Redisson 部分连接故障会走既有 MySQL 兜底或跳过限流，因此即便存在某种配额，也不能断言其始终严格生效[S1][S4]。

**结论表述：** 对“ResQ 每个普通用户每天最多能成功预约多少次”，基于本次获得的证据，答案应为“未证实/资料不足”，而不是给出任何具体次数。已确证的仅是：新预约尝试存在默认每分钟十次的用户级固定窗口限流，且可因 Redis 故障降级而跳过。[S1]

引用编号已核对。结论是否得到原文支持仍需核查。

## 来源列表

- [S1] 本地 `08_缓存与限流.md` — ResQ 缓存、限流与工程一致性边界 > 用户级固定窗口限流；Chunk `1b3ec5e4339ea89e55c9749c86cf0977d7918fd59ed09a3b9f9e52b8b6a357cb`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:41.003203+00:00）

  原文快照："ReservationRateLimiter 用用户 ID 与当前自然分钟编号构造键 rate:reservation:user:userId:minute。Lua 执行检查计数、INCR、首次 EXPIRE，键 TTL 120 秒，默认每分钟上限十次。是自然分钟固定窗口，不是滑动窗口或令牌桶。\n已完成的 MySQL 合法重试在限流前返回，新预约尝试才执行限流。特定 Redis 连接失败或超时跳过本次限流，保留业务降级；不能声称 Redis 故障仍严格执行分布式配额。"

- [S2] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > PENDING 与确认截止时间；Chunk `56d93ae903468845a4c9c4536608a36d217e87d6afc10b8c9171716b44ebb455`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:41.003214+00:00）

  原文快照："ReservationService.create 使用同一个截断到秒的 now 创建预约，设置 status=PENDING，expireAt=now.plusSeconds(confirmTimeoutSeconds)。确认期限配置默认值为 600 秒，不能把默认值说成任意部署的固定值。"

- [S3] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 源码依据 2：ReservationMapper；Chunk `c34ead44a33b0e335344820b243e98cc72ba55526415a9ffa4fd31c688b82784`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:41.003217+00:00）

  原文快照："来源：`src/main/resources/mapper/ReservationMapper.xml`，第 45—52 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```xml\n<!-- Day20：只有已到期的 PENDING 预约才能过期 -->\n     <update id=\"expireIfPendingAndDue\"> UPDATE reservation SET status = 'EXPIRED' WHERE id = #{id}\n          AND status = 'PENDING' AND expire_at IS NOT NULL AND expire_at &lt;= NOW(3) </update>\n     <!-- Day20：只有本人且未过期的待确认预约才能确认 -->\n     <update id=\"confirmIfPendingAndNotExpired\"> UPDATE reservation SET status = 'CONFIRMED' WHERE\n          id = #{id} AND user_id = #{userId} AND status = 'PENDING' AND expire_at IS NOT NULL AND\n          expire_at &gt; NOW(3) </update>\n```"

- [S4] 本地 `01_预约请求链路.md` — ResQ 预约请求完整处理链路 > 源码依据 1：reservation-flow；Chunk `f5cdc832255093d65701f0818f68ebb7676a9e3bda903f9d9dc430a77cd78926`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:43.138369+00:00）

  原文快照："来源：`docs/reservation-flow.md`，第 1—37 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```markdown\n# 预约业务流程\n\n本说明以当前 src/main 下的 Controller、Service、Mapper 和事务实现为准。早期内存模型与事务设计原文已归档，见 [学习归档索引](learning-archive.md)。\n\n## 创建预约\n\n1. JWT 拦截器校验身份，Controller 取得服务端用户 ID，校验 slotId 与 X-Request-Id。\n2. ReservationLockService 先从 MySQL 查询合法重试；新请求执行用户限流、登记 Redis PROCESSING，再获取对应时隙的 Redisson 锁。\n3. ReservationService.create 在事务中重新检查 requestId，以条件 SQL 把 AVAILABLE 且 slot_end > NOW(3) 的时隙更新为 RESERVED。受影响行数必须为 1。\n4. 插入 PENDING 预约并设置 expireAt；插入失败会回滚时隙抢占。登记提交后缓存删除，发布应用事件。\n5. 返回事务服务后更新 Redis SUCCESS。幂等请求仍以 MySQL 记录为最终依据；部分 Redis/Redisson 连接故障使用既有 MySQL 兜底分支。\n\nSpring 提交后事件监听器负责发送通知和超时消息。当前发送失败存在既有可靠性边界，不能据此宣称端到端消息不丢失。"

- [S5] 本地 `04_MySQL事务与条件更新.md` — ResQ MySQL 事务、时隙条件更新与状态流转 > 源码依据 1：ReservationMapper；Chunk `1649bf5e6a9a71dd46126f3f7b155963a155a77eaf471b0c538da32d60e06b15`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:43.164507+00:00）

  原文快照："来源：`src/main/resources/mapper/ReservationMapper.xml`，第 37—44 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```xml\n<!-- TODO(D13-CONFLICT): reserveSlotIfAvailable，原子地 AVAILABLE -> RESERVED。 -->\n     <update id=\"reserveSlotIfAvailable\"> UPDATE resource_slot SET status = 'RESERVED' WHERE id =\n          #{slotId} AND status = 'AVAILABLE' AND slot_end &gt; NOW(3) </update>\n     <!-- TODO(D13-CANCEL): releaseReservedSlot，RESERVED -> AVAILABLE；\n         Service 必须先成功取消所属预约，重复取消不得释放新预约的时隙。 -->\n     <update id=\"releaseReservedSlot\"> UPDATE resource_slot SET status = 'AVAILABLE' WHERE id =\n          #{slotId} AND status = 'RESERVED' </update>\n```"


## 运行记录

- 任务状态：completed
- 模型调用次数：5
- 研究轮数：2
- 搜索次数：1
- 网页读取次数：0
- 本地检索次数：3
- API 返回用量（Embedding 不计入）：[{"call": 1, "usage": {"prompt_tokens": 110, "completion_tokens": 50, "total_tokens": 160, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 110}, "model": "deepseek-flash"}, {"call": 2, "usage": {"prompt_tokens": 737, "completion_tokens": 99, "total_tokens": 836, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 225}, "model": "deepseek-flash"}, {"call": 3, "usage": {"prompt_tokens": 2826, "completion_tokens": 118, "total_tokens": 2944, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 2314}, "model": "deepseek-flash"}, {"call": 4, "usage": {"prompt_tokens": 6004, "completion_tokens": 921, "total_tokens": 6925, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 6004}, "model": "deepseek-flash"}, {"call": 5, "usage": {"prompt_tokens": 2756, "completion_tokens": 1096, "total_tokens": 3852, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 2756}, "model": "deepseek-flash"}]
