# ResQ 待确认预约超时后的资源状态与候补处理调研报告

## 核心结论

1. **资源状态：超时成功后释放时隙，预约状态变为 EXPIRED。** 超时逻辑 `expireIfPendingAndDue` 只把“已到期且仍为 PENDING”的预约更新为 EXPIRED；更新成功后，在同一事务内释放对应的 RESERVED 时隙，时隙状态由 RESERVED 变为 AVAILABLE[S1][S2]。如果影响行数为 0（即预约已不是 PENDING 或未到期），则返回 false，**不释放**时隙[S1]。释放失败时会抛异常并回滚，只在提交后失效缓存[S1]。

2. **释放条件严格依赖“更新预约成功”。** 原文明确写的是“影响行数为 0 时返回 false，不能释放时隙”，也就是说释放时隙的前提是先成功把预约更新为 EXPIRED[S1]。

3. **候补：本次获得的证据中，没有超时后的自动递补实现。** 现有资料明确说明，现行 `WaitlistService` **未实现取消预约后的自动递补**、VIP 优先级或多级配额，且“不得由 ZSet 数据结构推出已有自动递补”[S4]。由于超时取消与主动取消在状态上不同（EXPIRED vs CANCELLED）[S1]，且证据只覆盖“取消预约后的自动递补未实现”，**超时（EXPIRED）场景下的候补推进、通知、资格失效在本次证据中均未记载**。

## 技术比较与细节

| 维度 | 超时自动处理（EXPIRED） | 主动取消（CANCELLED） |
|---|---|---|
| 预约目标状态 | PENDING → EXPIRED[S1] | PENDING → CANCELLED[S1] |
| 触发/校验条件 | 到期且仍为 PENDING；行数为 0 返回 false[S1] | 先校验本人；PENDING → CANCELLED 成功后才释放[S1] |
| 时隙处理 | 更新成功后同一事务释放 RESERVED 时隙[S1] | 成功后才释放时隙，整个方法使用事务[S1] |
| 缓存 | 提交后失效缓存[S1] | 原文未提及缓存处理，**未证实** |
| 确认后能否走此分支 | — | 确认后的预约不能按此分支取消[S1] |

- 时隙状态流转总体规则：AVAILABLE → RESERVED；取消或过期成功后 RESERVED → AVAILABLE；确认预约**不释放**时隙[S2]。这与超时释放时隙的结论一致。
- 抢占时隙的原子条件：`UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)`，影响行数须为 1，否则视为冲突[S3]。
- 超时触发方式：RabbitMQ TTL 到期后进入死信队列，消费者调用超时业务；另有 `ReservationExpirationScheduler` 补偿扫描（首次默认等 10 秒，每轮后等 60 秒，每批最多 100 条），MQ 与补偿扫描均以数据库状态条件约束重复触发[S5]。等待队列与路由键按 `confirmTimeoutSeconds` 版本化，默认 600 秒[S6]。

## 候补机制现状

- 已实现的能力：加入候补与查询候补排名[S4]。入队条件为时隙 `status=RESERVED` 且 `slotEnd` 晚于当前时间；AVAILABLE 时隙无需候补，不存在时隙抛异常[S8]。
- 入队 Lua 逻辑：已存在则不改排名返回 0；否则分配递增序号并以 `ZADD NX` 加入 ZSet，对候补 Key 与序号 Key 设置 TTL[S7]。
- 未实现/未记载：取消预约后的自动递补、VIP 优先级、多级配额均未实现[S4]；**超时（EXPIRED）后的候补队列推进、候补通知、资格失效，在本次获得的证据中均未记载**。

## 局限性

- 关于“超时候补处理”，本次证据仅能证明“取消预约后的自动递补未实现”，**不能据此断言超时场景下完全没有相关实现**，仅能表述为本次获得的证据不足。
- 主动取消分支的缓存处理原文未提及，不能依据超时分支“提交后失效缓存”推导主动取消也有同样副作用。
- 候补 TTl 的具体取值、候补过期后用户资格如何处理，证据中未给出业务规则。
- 超时释放与状态更新的事务边界已知（同一事务）[S1]，但候补与事务的关系在证据中未涉及。

引用编号已核对。结论是否得到原文支持仍需核查。

## 来源列表

- [S1] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 超时取消与主动取消的区别；Chunk `7b7bdb56b0d96b3bd6f356239e971842333fe036527e5f589d5f752ae322ba91`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:57.614780+00:00）

  原文快照："自动超时实际状态是 EXPIRED，主动取消是 CANCELLED。expireIfPendingAndDue 仅把到期且仍 PENDING 的预约更新为 EXPIRED。影响行数为 0 时返回 false，不能释放时隙。更新成功后在同一事务释放 RESERVED 时隙；释放失败抛异常回滚，提交后失效缓存。\n主动 cancel 也先校验本人，PENDING -> CANCELLED 成功后才释放时隙，整个方法使用事务。确认后的预约不能按此分支取消。"

- [S2] 本地 `04_MySQL事务与条件更新.md` — ResQ MySQL 事务、时隙条件更新与状态流转 > 时隙与预约状态不同；Chunk `84e647c68e7e632a447e760cf4d190d61d4c72421bede2ab3786e2a20273f4bf`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:57.614800+00:00）

  原文快照："时隙 AVAILABLE -> RESERVED，取消或过期成功后 RESERVED -> AVAILABLE。预约 PENDING -> CONFIRMED/CANCELLED/EXPIRED。确认预约不释放时隙，历史预约记录保留，不能给历史全部 slot_id 加简单唯一约束。"

- [S3] 本地 `04_MySQL事务与条件更新.md` — ResQ MySQL 事务、时隙条件更新与状态流转 > 原子抢占时隙；Chunk `3887266dbae5d9cdab3b083660c111b3719e510d591921474414a9d19f9fd357`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:57.614804+00:00）

  原文快照："ResQ 按时隙状态抢占资源，不是一个总库存数字。reserveSlotIfAvailable 执行 UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)。影响行数必须等于 1，否则预约冲突。"

- [S4] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 当前范围和信息缺口；Chunk `327defbc4f6c8712cdde430b8e437398ff170515a825af079ae954f928a6be3a`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:57.637276+00:00）

  原文快照："当前已实现加入与查询候补排名。现行 WaitlistService 未实现取消预约后的自动递补、VIP 优先级或多级配额。不得由 ZSet 数据结构推出已有自动递补。没有找到“VIP 用户候补是否有优先权及具体加权公式”的实现证据。"

- [S5] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 触发与补偿；Chunk `bdffa54781d230cbcaeea19c2081090725c9e6c74f7d08696eb3427fd1767c7b`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:57.637287+00:00）

  原文快照："RabbitMQ TTL 到期转死信队列，消费者调用超时业务；ReservationExpirationScheduler 默认每轮完成后等待 60000 毫秒扫描，首次默认等待 10000 毫秒，每批最多 100 条。MQ 和补偿扫描都以数据库状态条件约束重复触发。"

- [S6] 本地 `06_RabbitMQ延迟与消费幂等.md` — ResQ RabbitMQ TTL 死信延迟消息与消费幂等 > 延迟不是插件实现；Chunk `16b1cf73fb15929ccc7fd393f88a554102f3b10a65fca6c64cb8fc1c90da21fd`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:57.637290+00:00）

  原文快照："ReservationTimeoutMqConfig 使用持久化 DirectExchange 和队列：等待队列设置消息 TTL 与死信交换机、路由键，到期后进入超时消费队列。等待队列与 routing key 按 confirmTimeoutSeconds 生成版本化名称，与预约确认期限共用配置项，默认 600 秒。"

- [S7] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 源码依据 2：waitlist_join；Chunk `bda2aca4ad1b5e75bcd1b4445b528cb9e8a8256bd99b13d1a9aeaa0bd0fc3bc4`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:58.396528+00:00）

  原文快照："来源：`src/main/resources/lua/waitlist_join.lua`，第 1—30 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```lua\n-- KEYS[1]: 候补 ZSet Key\n-- KEYS[2]: 递增序号 Key\n-- ARGV[1]: 用户 ID\n-- ARGV[2]: 过期秒数\n\nlocal waitlistKey = KEYS[1]\nlocal sequenceKey = KEYS[2]\nlocal userId = ARGV[1]\nlocal ttl = tonumber(ARGV[2])\n\nif not ttl or ttl < 1 or ttl % 1 ~= 0 then\n    return redis.error_reply(\"Invalid TTL\")\nend\n\n-- 1. 已经加入过候补，不改变原有排名\nif redis.call(\"ZSCORE\", waitlistKey, userId) then\n    return 0\nend\n\n-- 2. 为新用户分配递增序号\nlocal sequence = redis.call(\"INCR\", sequenceKey)\n\n-- 3. 按序号加入候补队列\nredis.call(\"ZADD\", waitlistKey, \"NX\", sequence, userId)\n\n-- 4. 设置候补数据的过期时间\nredis.call(\"EXPIRE\", waitlistKey, ttl)\nredis.call(\"EXPIRE\", sequenceKey, ttl)\n\nreturn 1\n```"

- [S8] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 入队条件；Chunk `20313a76d3a8c3b944db7cf717bc07febed10e3be49b138de61b471655757cd0`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:53:58.396539+00:00）

  原文快照："WaitlistService.join 校验 slotId 与 userId 均为正数，查询 MySQL 时隙。只允许 status=RESERVED 且 slotEnd 晚于当前时间的时隙加入候补。不存在时隙抛异常，AVAILABLE 时隙无需候补。"


## 运行记录

- 任务状态：completed
- 模型调用次数：5
- 研究轮数：2
- 搜索次数：0
- 网页读取次数：0
- 本地检索次数：3
- API 返回用量（Embedding 不计入）：[{"call": 1, "usage": {"prompt_tokens": 110, "completion_tokens": 44, "total_tokens": 154, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 110}, "model": "deepseek-flash"}, {"call": 2, "usage": {"prompt_tokens": 731, "completion_tokens": 102, "total_tokens": 833, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 219}, "model": "deepseek-flash"}, {"call": 3, "usage": {"prompt_tokens": 3100, "completion_tokens": 76, "total_tokens": 3176, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 3100}, "model": "deepseek-flash"}, {"call": 4, "usage": {"prompt_tokens": 4545, "completion_tokens": 772, "total_tokens": 5317, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 4545}, "model": "deepseek-flash"}, {"call": 5, "usage": {"prompt_tokens": 3552, "completion_tokens": 1047, "total_tokens": 4599, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 3552}, "model": "deepseek-flash"}]
