# ResQ VIP 用户候补优先权及加权公式调研报告

## 核心结论

**资料中没有记载 ResQ 的 VIP 用户候补优先权规则，也没有记载任何候补加权公式。** 本地知识库中的业务文档与源码片段均未提供 VIP 优先级或加权计算的实现证据，因此无法按实际业务规则给出答案。

具体依据如下：

- 本地业务文档明确将该问题列为信息缺口：“没有找到‘VIP 用户候补是否有优先权及具体加权公式’的实现证据”，并指出“现行 WaitlistService 未实现取消预约后的自动递补、VIP 优先级或多级配额”[S1]。
- 文档同时警示不得从数据结构反推业务功能：“不得由 ZSet 数据结构推出已有自动递补”[S1]。同理，也不能从 ZSet 的 score 机制推断存在 VIP 加权。

## 技术比较：现行候补排队机制 vs. VIP 加权机制

| 对比项 | 现行候补机制（有原文支持） | VIP 优先权 / 加权公式（未记载） |
|---|---|---|
| 排序依据 | 按递增序号先到先排；新用户通过 `INCR` 获得序号，以该序号作为 ZSet score，`ZADD NX` 加入队列[S3][S4] | 资料不足，无任何加权规则记载 |
| VIP 识别 | 源码片段中无 VIP 字段、无 VIP 分支[S3] | 资料不足 |
| 重复加入行为 | 已存在用户 `ZSCORE` 判断后返回 0，不改变原排名[S3][S4] | 未证实是否对 VIP 有特殊处理 |
| 排名查询 | `ZRANK` 零起始，展示时加一[S2][S4] | 未证实是否对 VIP 做额外换算 |
| 自动递补 | 未实现[S1] | 不适用 |

从源码片段看，`waitlist_join.lua` 的入队逻辑仅涉及用户 ID、递增序号和 TTL，没有 VIP 参数或权重计算分支[S3]；`WaitlistService.get` 仅做 `ZRANK` 与 `ZSET size` 查询[S2]。这只能说明**现有片段中未体现 VIP 加权**，不能据此断言系统其他部分一定不存在相关逻辑——但就本次提供的资料而言，没有任何支持性证据。

## 信息缺口

以下规则在本地资料中**没有记载**，无法回答，不应编造：

1. ResQ 是否对 VIP 用户设置候补优先权（有无该业务规则本身）。
2. VIP 优先权的具体加权公式（如权重系数、加分项、计算公式）。
3. VIP 身份的判定来源（字段、等级划分等）。
4. VIP 优先权与“先到先排”序号机制的交互方式（例如是否叠加、是否覆盖）。
5. VIP 优先级是否与多级配额相关（文档仅提及“多级配额”未实现，未展开定义）[S1]。

## 局限性说明

- 本报告结论仅基于所提供的本地文档与源码片段（版本 resq-4384437-day5-v1）。这些片段覆盖候补入队、排名查询、时隙抢占、延迟消息、限流等主题，但均未涉及 VIP 候补规则。
- 公开技术资料（如通用 Redis ZSet 排序、加权排队模式）只能说明“技术上可实现加权”，**不能推断 ResQ 的实际业务规则**，故本报告未将其作为项目事实引用。
- 若需确认 VIP 规则，建议直接核查 `WaitlistService`、`waitlist_join.lua` 的完整实现及需求文档中关于会员等级的章节；现有证据不足以支撑任何具体公式。

引用编号已核对。结论是否得到原文支持仍需核查。

## 来源列表

- [S1] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 当前范围和信息缺口；Chunk `327defbc4f6c8712cdde430b8e437398ff170515a825af079ae954f928a6be3a`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T07:41:29.157697+00:00）

  原文快照："当前已实现加入与查询候补排名。现行 WaitlistService 未实现取消预约后的自动递补、VIP 优先级或多级配额。不得由 ZSet 数据结构推出已有自动递补。没有找到“VIP 用户候补是否有优先权及具体加权公式”的实现证据。"

- [S2] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 源码依据 1：WaitlistService；Chunk `369be76c056ef2dfea4e700de9dffc641210c3b513dec435bb33ab76bd143294`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T07:41:29.157712+00:00）

  原文快照："来源：`src/main/java/com/resq/service/WaitlistService.java`，第 91—115 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```java\n// 查询当前用户候补状态\n    public WaitlistVO get(Long slotId, Long userId) {\n\n        validateIds(slotId, userId);\n        requireSlot(slotId);\n\n        String key = waitlistKey(slotId);\n        String member = String.valueOf(userId);\n\n        // ZRANK 从 0 开始\n        Long rank = redisTemplate.opsForZSet()\n                .rank(key, member);\n\n        Long total = redisTemplate.opsForZSet()\n                .size(key);\n\n        return new WaitlistVO(\n                slotId,\n                rank != null,\n                rank == null ? null : rank + 1,\n                total == null ? 0L : total\n        );\n    }\n```"

- [S3] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > 源码依据 2：waitlist_join；Chunk `bda2aca4ad1b5e75bcd1b4445b528cb9e8a8256bd99b13d1a9aeaa0bd0fc3bc4`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T07:41:29.157716+00:00）

  原文快照："来源：`src/main/resources/lua/waitlist_join.lua`，第 1—30 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```lua\n-- KEYS[1]: 候补 ZSet Key\n-- KEYS[2]: 递增序号 Key\n-- ARGV[1]: 用户 ID\n-- ARGV[2]: 过期秒数\n\nlocal waitlistKey = KEYS[1]\nlocal sequenceKey = KEYS[2]\nlocal userId = ARGV[1]\nlocal ttl = tonumber(ARGV[2])\n\nif not ttl or ttl < 1 or ttl % 1 ~= 0 then\n    return redis.error_reply(\"Invalid TTL\")\nend\n\n-- 1. 已经加入过候补，不改变原有排名\nif redis.call(\"ZSCORE\", waitlistKey, userId) then\n    return 0\nend\n\n-- 2. 为新用户分配递增序号\nlocal sequence = redis.call(\"INCR\", sequenceKey)\n\n-- 3. 按序号加入候补队列\nredis.call(\"ZADD\", waitlistKey, \"NX\", sequence, userId)\n\n-- 4. 设置候补数据的过期时间\nredis.call(\"EXPIRE\", waitlistKey, ttl)\nredis.call(\"EXPIRE\", sequenceKey, ttl)\n\nreturn 1\n```"

- [S4] 本地 `07_候补与资源状态.md` — ResQ 候补队列、排名与资源状态 > Lua 原子排队与去重；Chunk `21a612c843eb037a59b78409cd167f8482097a554feed08e9791d51cd40a1099`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T07:41:29.163638+00:00）

  原文快照："waitlist_join.lua 先 ZSCORE 判断是否已在队列；已有用户返回 0 且不改变排名。新用户 INCR 序号，以序号作为 ZSet score，ZADD NX 加入。等待集合和序号键都设置与时隙剩余时间对应的 TTL。\n候补键为 resq:waitlist:slot:slotId，序号键为 resq:waitlist:seq:slotId。按递增序号先到先排。查询 ZRANK 是零起始，展示时加一。"

- [S5] 本地 `04_MySQL事务与条件更新.md` — ResQ MySQL 事务、时隙条件更新与状态流转 > 原子抢占时隙；Chunk `3887266dbae5d9cdab3b083660c111b3719e510d591921474414a9d19f9fd357`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T07:41:29.163654+00:00）

  原文快照："ResQ 按时隙状态抢占资源，不是一个总库存数字。reserveSlotIfAvailable 执行 UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)。影响行数必须等于 1，否则预约冲突。"

- [S6] 本地 `06_RabbitMQ延迟与消费幂等.md` — ResQ RabbitMQ TTL 死信延迟消息与消费幂等 > 源码依据 2：ReservationTimeoutMqConfig；Chunk `287d8b27575edcc02c63484ee70cb81b63e03f64f6c60f5acefff749424ab35e`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T07:41:30.028954+00:00）

  原文快照："来源：`src/main/java/com/resq/config/ReservationTimeoutMqConfig.java`，第 43—52 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```java\n// 根据期限生成不同的等待队列名称\n        public String delayQueueName() {\n                return DELAY_QUEUE + \".\" + confirmTimeoutSeconds + \"s\";\n        }\n\n        // 根据期限生成不同的路由键\n        public String delayRoutingKey() {\n                return DELAY_ROUTING_KEY + \".\" + confirmTimeoutSeconds + \"s\";\n        }\n```"

- [S7] 本地 `08_缓存与限流.md` — ResQ 缓存、限流与工程一致性边界 > 用户级固定窗口限流；Chunk `1b3ec5e4339ea89e55c9749c86cf0977d7918fd59ed09a3b9f9e52b8b6a357cb`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T07:41:30.028965+00:00）

  原文快照："ReservationRateLimiter 用用户 ID 与当前自然分钟编号构造键 rate:reservation:user:userId:minute。Lua 执行检查计数、INCR、首次 EXPIRE，键 TTL 120 秒，默认每分钟上限十次。是自然分钟固定窗口，不是滑动窗口或令牌桶。\n已完成的 MySQL 合法重试在限流前返回，新预约尝试才执行限流。特定 Redis 连接失败或超时跳过本次限流，保留业务降级；不能声称 Redis 故障仍严格执行分布式配额。"


## 运行记录

- 任务状态：completed
- 模型调用次数：5
- 研究轮数：2
- 搜索次数：0
- 网页读取次数：0
- 本地检索次数：3
- API 返回用量（Embedding 不计入）：[{"call": 1, "usage": {"prompt_tokens": 121, "completion_tokens": 63, "total_tokens": 184, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 121}, "model": "deepseek-flash"}, {"call": 2, "usage": {"prompt_tokens": 761, "completion_tokens": 110, "total_tokens": 871, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 249}, "model": "deepseek-flash"}, {"call": 3, "usage": {"prompt_tokens": 3576, "completion_tokens": 79, "total_tokens": 3655, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 3576}, "model": "deepseek-flash"}, {"call": 4, "usage": {"prompt_tokens": 4931, "completion_tokens": 1081, "total_tokens": 6012, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 4931}, "model": "deepseek-flash"}, {"call": 5, "usage": {"prompt_tokens": 3492, "completion_tokens": 812, "total_tokens": 4304, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 3492}, "model": "deepseek-flash"}]
