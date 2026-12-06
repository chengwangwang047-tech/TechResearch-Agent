# ResQ 预约确认与超时取消机制技术调研报告

## 一、核心结论

1. **预约确认采用“条件更新 + 竞争兜底”实现**：`ReservationService.confirm` 先按用户归属查询预约，若已为 `CONFIRMED` 直接返回；否则执行 `confirmIfPendingAndNotExpired` 条件 SQL，仅当预约属于本人、状态为 `PENDING` 且 `expire_at > NOW(3)` 时更新为 `CONFIRMED`。影响行数不为 1 时重新查询，若已被并发确认则返回最新记录，否则抛出冲突异常[S3][S2]。
2. **超时取消的真实状态是 `EXPIRED`，与主动取消的 `CANCELLED` 区分**：`expireIfPendingAndDue` 仅将 `PENDING` 且 `expire_at <= NOW(3)` 的预约更新为 `EXPIRED`；影响行数为 0 时返回 false 且不释放时隙，更新成功后在同一事务释放 RESERVED 时隙[S2][S4]。
3. **超时触发由“延迟消息 + 到期扫描”共同完成**：RabbitMQ 延迟消息与到期扫描共同触发超时处理，扫描用于补偿[S6]；延迟通过 TTL + 死信交换机实现，等待队列名称按 `confirmTimeoutSeconds` 版本化，默认 600 秒[S9]。
4. **确认期限默认 600 秒，但不可视为任意部署的固定值**：`create` 以截断到秒的同一 `now` 设置 `expireAt = now + confirmTimeoutSeconds`，配置默认值为 600 秒[S7]。
5. **消息发送发生在事务提交后，且存在可靠性边界**：Spring 提交后事件监听器负责发送通知和超时消息，发送失败存在既有可靠性边界，不能宣称端到端消息不丢失[S1][S6]。

## 二、预约确认流程

### 2.1 创建阶段的待确认状态

`ReservationService.create` 在事务中重新检查 requestId，以条件 SQL 把 `AVAILABLE` 且 `slot_end > NOW(3)` 的时隙更新为 `RESERVED`，受影响行数必须为 1；随后插入 `PENDING` 预约并设置 `expireAt`，插入失败会回滚时隙抢占[S1]。创建使用同一个截断到秒的 `now` 设置状态与截止时间[S7]。

### 2.2 确认的执行路径

| 步骤 | 行为 | 证据 |
| --- | --- | --- |
| 1 | 查询预约并校验用户归属 | [S3] |
| 2 | 若已 `CONFIRMED` 直接返回（幂等返回） | [S3] |
| 3 | 执行 `confirmIfPendingAndNotExpired` 条件更新 | [S3][S2] |
| 4 | 更新失败时重查：若已 `CONFIRMED` 返回最新，否则抛 `ReservationConflictException` | [S3] |
| 5 | 返回更新后的预约 | [S3] |

条件更新的 SQL 谓词为 `id = #{id} AND user_id = #{userId} AND status = 'PENDING' AND expire_at IS NOT NULL AND expire_at > NOW(3)`[S2]，即确认只对本人、未过期的待确认预约生效。

### 2.3 确认对时隙的影响

**确认预约不释放时隙**，时隙保持 `RESERVED`；预约状态 `PENDING -> CONFIRMED`[S5]。历史预约记录保留，因此不能对全部历史 `slot_id` 加简单唯一约束[S5][S6]。

## 三、超时取消机制

### 3.1 触发方式

- **延迟消息**：`ReservationTimeoutMqConfig` 使用持久化 DirectExchange 与等待队列，等待队列设置消息 TTL 与死信交换机、路由键，到期后进入超时消费队列；等待队列与 routing key 按 `confirmTimeoutSeconds` 生成版本化名称，与确认期限共用配置项，默认 600 秒[S9]。
- **到期扫描**：与 RabbitMQ 延迟消息共同触发超时处理，扫描用于补偿[S6]。

### 3.2 状态流转与条件更新

| 入口 | 条件与结果 | 证据 |
| --- | --- | --- |
| 确认 | 本人、`PENDING` 且 `expire_at > NOW(3)`，更新为 `CONFIRMED` | [S6][S2] |
| 取消（主动） | 本人、`PENDING`，更新为 `CANCELLED`，再释放 `RESERVED` 时隙；整段一个事务 | [S4][S6] |
| 超时 | `PENDING` 且 `expire_at <= NOW(3)`，更新为 `EXPIRED` 并释放时隙 | [S4][S6] |

`expireIfPendingAndDue` 的 SQL 谓词为 `id = #{id} AND status = 'PENDING' AND expire_at IS NOT NULL AND expire_at <= NOW(3)`[S2]，仅把到期且仍为 `PENDING` 的预约更新为 `EXPIRED`。

### 3.3 释放时隙与事务边界

超时处理中，影响行数为 0 时返回 false 且**不能释放时隙**；更新成功后**在同一事务**释放 `RESERVED` 时隙，释放失败抛异常回滚，**提交后失效缓存**[S4]。主动 `cancel` 同样先校验本人，`PENDING -> CANCELLED` 成功后才释放时隙，整个方法使用事务；确认后的预约不能按此分支取消[S4]。

重复取消、确认后取消或状态竞争导致条件更新失败，返回 409，不能再次释放新预约占用的时隙；真正的释放失败继续返回安全的 500 并回滚[S6]。

> 注意：证据仅记载“超时释放成功后提交后失效缓存”[S4]，**未记载确认操作是否失效缓存**，本报告不对此作推断。

## 四、两种取消路径的对比

| 维度 | 主动取消 | 自动超时 |
| --- | --- | --- |
| 目标状态 | `CANCELLED` | `EXPIRED` |
| 前置条件 | 本人、`PENDING` | `PENDING` 且 `expire_at <= NOW(3)` |
| 触发方式 | 用户调用 cancel | RabbitMQ 延迟消息 + 到期扫描补偿 |
| 释放时隙 | 条件更新成功后释放，同一事务 | 条件更新成功后释放，同一事务；影响行数为 0 不释放 |
| 失败返回 | 条件更新失败返回 409 | 影响行数为 0 返回 false |
| 证据 | [S4][S6] | [S2][S4][S6] |

## 五、事件与消息的时序区分

按证据明确区分两个层次：

- **事务内**：`ReservationService.create` 在事务中完成时隙抢占与 `PENDING` 插入，并“登记提交后缓存删除，发布应用事件”[S1]。
- **事务提交后**：Spring 提交后事件监听器负责发送通知和超时消息[S1][S6]。

二者不可合并为同一时刻：应用事件在事务中发布，而真正的通知/超时**消息发送**由提交后监听器执行。证据同时指出，当前发送失败存在既有可靠性边界，不能据此宣称端到端消息不丢失；缓存与数据库也不是原子更新[S6]。到期扫描仅作为补偿，不能据此扩大为所有 MQ 事件的可靠投递保证[S6]。

## 六、公开资料对比（通用原理，非 ResQ 事实）

公开资料讨论了“延迟队列”与“定时扫描”两种超时关单方案的取舍[S10]，可作为理解 ResQ 组合方案的通用背景：延迟队列及时性好但消息可能丢失需补偿；定时扫描以数据库状态为真相、可靠但有时延；实践中常“延迟队列负责及时、定时扫描兜底”[S10]。ResQ 的“延迟消息 + 到期扫描补偿”结构[S6]与该通用思路方向一致，但 **ResQ 的具体实现细节（TTL 死信、版本化队列名、条件 SQL 谓词等）均以本地证据为准，公开资料不构成其实现依据**。

## 七、局限性

1. **确认竞争的更细边界资料不足**：证据明确“确认竞争的更详细边界仍以现有代码和审计记录为准”[S6]，本次未获得更细粒度的并发竞争分析原文，无法进一步展开。
2. **超时消费端幂等实现细节未完整覆盖**：本地证据描述了延迟消息的 TTL/死信配置[S9]与条件更新语义[S2][S4]，但本次获得的片段**未完整呈现超时消费者的幂等处理代码**，该部分资料不足以断言其全部实现（例如重复消费时的具体分支）。
3. **到期扫描的调度频率、扫描范围与批处理策略**：证据仅说明扫描用于补偿[S6]，**未记载扫描周期、批量大小等参数**，资料不足，不能由公开资料的通用做法[S10]推断 ResQ 的具体配置。
4. **确认操作是否触发缓存失效未记载**：仅有超时路径“提交后失效缓存”的记载[S4]，确认路径的缓存副作用资料不足，不作推断。
5. **消息可靠性边界的具体范围**：证据指出存在既有可靠性边界且不能宣称端到端不丢[S1][S6]，但**未给出该边界的逐项清单**（哪些失败点、如何补偿），资料不足。
6. **本报告仅基于所列证据**，上述缺口仅代表本次获得的证据不足，不据此断言项目整体缺失相应实现。


引用编号已核对。结论是否得到原文支持仍需核查。

## 来源列表

- [S1] 本地 `01_预约请求链路.md` — ResQ 预约请求完整处理链路 > 源码依据 1：reservation-flow；Chunk `f5cdc832255093d65701f0818f68ebb7676a9e3bda903f9d9dc430a77cd78926`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:14.978858+00:00）

  原文快照："来源：`docs/reservation-flow.md`，第 1—37 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```markdown\n# 预约业务流程\n\n本说明以当前 src/main 下的 Controller、Service、Mapper 和事务实现为准。早期内存模型与事务设计原文已归档，见 [学习归档索引](learning-archive.md)。\n\n## 创建预约\n\n1. JWT 拦截器校验身份，Controller 取得服务端用户 ID，校验 slotId 与 X-Request-Id。\n2. ReservationLockService 先从 MySQL 查询合法重试；新请求执行用户限流、登记 Redis PROCESSING，再获取对应时隙的 Redisson 锁。\n3. ReservationService.create 在事务中重新检查 requestId，以条件 SQL 把 AVAILABLE 且 slot_end > NOW(3) 的时隙更新为 RESERVED。受影响行数必须为 1。\n4. 插入 PENDING 预约并设置 expireAt；插入失败会回滚时隙抢占。登记提交后缓存删除，发布应用事件。\n5. 返回事务服务后更新 Redis SUCCESS。幂等请求仍以 MySQL 记录为最终依据；部分 Redis/Redisson 连接故障使用既有 MySQL 兜底分支。\n\nSpring 提交后事件监听器负责发送通知和超时消息。当前发送失败存在既有可靠性边界，不能据此宣称端到端消息不丢失。"

- [S2] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 源码依据 2：ReservationMapper；Chunk `c34ead44a33b0e335344820b243e98cc72ba55526415a9ffa4fd31c688b82784`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:14.978875+00:00）

  原文快照："来源：`src/main/resources/mapper/ReservationMapper.xml`，第 45—52 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```xml\n<!-- Day20：只有已到期的 PENDING 预约才能过期 -->\n     <update id=\"expireIfPendingAndDue\"> UPDATE reservation SET status = 'EXPIRED' WHERE id = #{id}\n          AND status = 'PENDING' AND expire_at IS NOT NULL AND expire_at &lt;= NOW(3) </update>\n     <!-- Day20：只有本人且未过期的待确认预约才能确认 -->\n     <update id=\"confirmIfPendingAndNotExpired\"> UPDATE reservation SET status = 'CONFIRMED' WHERE\n          id = #{id} AND user_id = #{userId} AND status = 'PENDING' AND expire_at IS NOT NULL AND\n          expire_at &gt; NOW(3) </update>\n```"

- [S3] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 源码依据 1：ReservationService；Chunk `a71369a5ce3625fe8c1f3627c973d049adc2b693282aaa92792eb7f306815fd2`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:14.978880+00:00）

  原文快照："来源：`src/main/java/com/resq/service/ReservationService.java`，第 289—329 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```java\npublic Reservation confirm(\n            Long authenticatedUserId,\n            Long reservationId) {\n\n        // 1. 查询预约并校验用户归属\n        Reservation existing = findById(\n                authenticatedUserId,\n                reservationId);\n\n        // 2. 已经确认的预约，直接返回\n        if (\"CONFIRMED\".equals(existing.getStatus())) {\n            return existing;\n        }\n\n        // 3. MySQL 条件更新，尝试确认预约\n        int updated = reservationMapper\n                .confirmIfPendingAndNotExpired(\n                        reservationId,\n                        authenticatedUserId);\n\n        // 4. 更新失败，重新检查状态\n        if (updated != 1) {\n\n            Reservation latest = findById(\n                    authenticatedUserId,\n                    reservationId);\n\n            // 可能是另一个并发确认请求已经成功\n            if (\"CONFIRMED\".equals(latest.getStatus())) {\n                return latest;\n            }\n\n            throw new ReservationConflictException(\n                    \"预约已取消、已过期或超过确认期限，无法确认\");\n        }\n\n        // 5. 返回更新后的预约\n        return findById(authenticatedUserId, reservationId);\n    }\n```"

- [S4] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > 超时取消与主动取消的区别；Chunk `7b7bdb56b0d96b3bd6f356239e971842333fe036527e5f589d5f752ae322ba91`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:15.002901+00:00）

  原文快照："自动超时实际状态是 EXPIRED，主动取消是 CANCELLED。expireIfPendingAndDue 仅把到期且仍 PENDING 的预约更新为 EXPIRED。影响行数为 0 时返回 false，不能释放时隙。更新成功后在同一事务释放 RESERVED 时隙；释放失败抛异常回滚，提交后失效缓存。\n主动 cancel 也先校验本人，PENDING -> CANCELLED 成功后才释放时隙，整个方法使用事务。确认后的预约不能按此分支取消。"

- [S5] 本地 `04_MySQL事务与条件更新.md` — ResQ MySQL 事务、时隙条件更新与状态流转 > 时隙与预约状态不同；Chunk `84e647c68e7e632a447e760cf4d190d61d4c72421bede2ab3786e2a20273f4bf`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:15.002913+00:00）

  原文快照："时隙 AVAILABLE -> RESERVED，取消或过期成功后 RESERVED -> AVAILABLE。预约 PENDING -> CONFIRMED/CANCELLED/EXPIRED。确认预约不释放时隙，历史预约记录保留，不能给历史全部 slot_id 加简单唯一约束。"

- [S6] 本地 `01_预约请求链路.md` — ResQ 预约请求完整处理链路 > 源码依据 1：reservation-flow；Chunk `3e4e9b7286276656e31216e0780a4a0a44015497431d6a0a356674fe871c674d`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:15.002920+00:00）

  原文快照："事件监听器负责发送通知和超时消息。当前发送失败存在既有可靠性边界，不能据此宣称端到端消息不丢失。缓存与数据库也不是原子更新。\n\n## 状态变化\n\n| 入口 | 条件与结果 |\n| --- | --- |\n| 创建 | 可预约时隙被抢占后，插入 PENDING |\n| 确认 | 本人、PENDING 且 expire_at > NOW(3)，条件更新为 CONFIRMED |\n| 取消 | 本人、PENDING，条件更新为 CANCELLED，再释放 RESERVED 时隙；整段使用一个事务 |\n| 超时 | PENDING 且 expire_at <= NOW(3)，条件更新为 EXPIRED 并释放时隙 |\n\n重复取消、确认后取消或状态竞争导致条件更新失败，返回 409，不能再次释放新预约占用的时隙。真正的释放失败继续返回安全的 500 并回滚。确认竞争的更详细边界仍以现有代码和审计记录为准。\n\nRabbitMQ 延迟消息与到期扫描共同触发超时处理；扫描用于补偿，不能据此扩大为所有 MQ 事件的可靠投递保证。历史预约会保留，不能通过简单 UNIQUE(slot_id) 限制全部历史。\n\n## 证据与测试\n\n- ReservationHttpContractTest：请求参数与响应契约。\n- ReservationServiceTest：期限、事件、影响行数与异常分支。"

- [S7] 本地 `02_确认与超时取消.md` — ResQ 待确认预约、确认与超时取消机制 > PENDING 与确认截止时间；Chunk `56d93ae903468845a4c9c4536608a36d217e87d6afc10b8c9171716b44ebb455`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:16.723313+00:00）

  原文快照："ReservationService.create 使用同一个截断到秒的 now 创建预约，设置 status=PENDING，expireAt=now.plusSeconds(confirmTimeoutSeconds)。确认期限配置默认值为 600 秒，不能把默认值说成任意部署的固定值。"

- [S8] 本地 `08_缓存与限流.md` — ResQ 缓存、限流与工程一致性边界 > 用户级固定窗口限流；Chunk `1b3ec5e4339ea89e55c9749c86cf0977d7918fd59ed09a3b9f9e52b8b6a357cb`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:16.723326+00:00）

  原文快照："ReservationRateLimiter 用用户 ID 与当前自然分钟编号构造键 rate:reservation:user:userId:minute。Lua 执行检查计数、INCR、首次 EXPIRE，键 TTL 120 秒，默认每分钟上限十次。是自然分钟固定窗口，不是滑动窗口或令牌桶。\n已完成的 MySQL 合法重试在限流前返回，新预约尝试才执行限流。特定 Redis 连接失败或超时跳过本次限流，保留业务降级；不能声称 Redis 故障仍严格执行分布式配额。"

- [S9] 本地 `06_RabbitMQ延迟与消费幂等.md` — ResQ RabbitMQ TTL 死信延迟消息与消费幂等 > 延迟不是插件实现；Chunk `16b1cf73fb15929ccc7fd393f88a554102f3b10a65fca6c64cb8fc1c90da21fd`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-06T08:05:16.723330+00:00）

  原文快照："ReservationTimeoutMqConfig 使用持久化 DirectExchange 和队列：等待队列设置消息 TTL 与死信交换机、路由键，到期后进入超时消费队列。等待队列与 routing key 按 confirmTimeoutSeconds 生成版本化名称，与预约确认期限共用配置项，默认 600 秒。"

- [S10] 订单超时未支付自动关单：延迟队列与定时扫描两种方案的工程取舍 — https://cloud.tencent.com.cn/developer/article/2803021（获取时间 2026-12-06T08:05:16.909414+00:00）

  原文快照："用户3066938\n\n社区首页 >专栏 >订单超时未支付自动关单：延迟队列与定时扫描两种方案的工程取舍\n\n# 订单超时未支付自动关单：延迟队列与定时扫描两种方案的工程取舍\n原创\n用户3066938\n\n发布于 2026-12-05 18:25:06\n\n发布于 2026-12-05 18:25:06\n\n290\n\n举报\n\n凡是涉及下单支付的系统，都有一个躲不掉的需求：用户下了单没付钱，库存却被占着，得在超时后把订单取消、把库存放回去。这个超时关单看着简单，做起来有不少坑：关早了用户正要付却被取消，关晚了库存一直被占。这篇对比两种主流实现——延迟队列和定时扫描，并给出可运行代码。\n\n#### 一、需求拆解：超时关单到底要保证什么\n\n先明确几个硬要求。第一，准确性：订单到了超时时间点必须关，不能无限拖延。第二，幂等：关单动作可能触发多次，重复执行不能出问题，尤其不能重复退库存。第三，并发安全：用户支付成功和超时关单可能同时发生，必须保证二者只有一个生效。第四，可取消：如果用户最终付了款，定时任务要能识别并跳过。\n\n这四条里，第三条最容易出事——用户卡在最后一秒付款，系统同时判定超时，结果钱扣了订单却被关。下面两个方案都会专门处理这个竞态。\n\n#### 二、方案一：延迟队列\n\n思路是下单时投递一条延迟消息，消息在指定时间后才被消费，消费者收到消息时检查订单状态，未支付就关单。常见的实现有三种：用消息中间件的延迟消息功能、用 Redis 的有序集合按时间排序轮询、用 Redis 的键过期事件通知。这里给出基于有序集合的实现，因为它可控性最好、不依赖特定中间件。\n\n代码语言：txt\n\nAI代码解释\n\n复制\n# 基于 Redis 有序集合的延迟队列\nimport time\n\nclass DelayQueue:\n    def __init__(self, rds, key='order:delay'):\n        self.rds = rds\n        self.key = key\n\n    def push(self, order_id, delay_seconds):\n        due = int(time.time()) + delay_seconds\n        self.rds.zadd(self.key, {order_id: due})\n\n    def pop_due(self, limit=100):\n        now = int(time.time())\n        items = self.rds.zrangebyscore(self.key, 0, now, start=0, num=limit)\n        if not items:\n            return []\n        # 用 Lua 保证取出即删除的原子性，防止并发重复消费\n        lua = \"\"\"\n        local removed = {}\n        for _, member in ipairs(ARGV) do\n          local n = redis.call('ZREM', KEYS[1], member)\n          if n == 1 then table.insert(removed, member) end\n        end\n        return removed\n        \"\"\"\n        return self.rds.eval(lua, 1, self.key, *items)\n\n    def cancel(self, order_id):\n        # 支付成功后主动移除延迟任务\n        self.rds.zrem(self.key, order_id)\npop_due 里用 Lua 脚本把读取和删除合成一个原子操作，这是防止多个消费者拿到同一条消息的关键。支付成功时调用 cancel 把任务摘掉，消费者就不会再关这个单。\n\n消费者逻辑要注意二次校验：拿到到期订单后，再查一次数据库确认仍是未支付状态，才执行关单。因为延迟队列只是提醒，状态以数据库为准。\n\n代码语言：txt\n\nAI代码解释\n\n复制\ndef consume_order_timeout(order_id):\n    # 二次校验：只有仍是待支付才关单\n    changed = db.execute(\n        \"UPDATE orders SET status='CLOSED' \"\n        \"WHERE order_id=? AND status='PENDING'\",\n        (order_id,))\n    if changed == 0:\n        return          # 已支付或已关闭，幂等跳过\n\n    # 关单成功后才回补库存，且在同一事务内\n    with db.transaction():\n        rows = db.query(\"SELECT sku_id, qty FROM order_items WHERE order_id=?\",\n                        order_id)\n        for r in rows:\n            db.execute(\"UPDATE stock SET available=available+? WHERE sku_id=?\",\n                       (r.qty, r.sku_id))\n            db.execute(\"INSERT INTO stock_log(order_id,sku_id,qty,type) \"\n                       \"VALUES(?,?,?,'RELEASE')\", order_id, r.sku_id, r.qty)\n这里的状态条件更新 WHERE status='PENDING' 就是并发安全的保证：多个消费者同时处理同一单，只有一个能更新成功，其余都跳过。库存回补和关单放在同一事务里，避免关了单却没退库存。\n\n#### 三、方案二：定时扫描\n\n思路更简单：起一个定时任务，每隔一段时间扫描所有超时未支付的订单，批量关单。\n\n代码语言：txt\n\nAI代码解释\n\n复制\nfrom datetime import datetime, timedelta\n\ndef scan_and_close(batch=500):\n    deadline = datetime.now() - timedelta(minutes=30)\n    last_id = 0\n    while True:\n        orders = db.query(\n            \"SELECT order_id FROM orders \"\n            \"WHERE status='PENDING' AND created_at<? AND order_id>? \"\n            \"ORDER BY order_id LIMIT ?\",\n            (deadline, last_id, batch))\n        if not orders:\n            break\n        for o in orders:\n            consume_order_timeout(o.order_id)   # 复用同一个关单函数\n        last_id = orders[-1].order_id\n定时扫描的优点是简单、可靠、不依赖额外组件，订单状态就是唯一真相，不会出现消息丢了订单没关的情况。缺点是有时延——扫描周期是 5 分钟，订单最多会晚 5 分钟关；订单量大时全表扫描有压力，需要给 (status, created_at) 建联合索引。\n\n#### 四、两种方案怎么选\n\n维度\n\n延迟队列\n\n定时扫描\n\n---|---|---\n\n关单及时性\n\n秒级，到点即关\n\n取决于扫描周期，分钟级\n\n实现复杂度\n\n较高，要维护队列\n\n简单，一条 SQL 搞定\n\n订单量大时\n\n优势明显，按到期时间取\n\n需分页加索引，有扫描压力\n\n可靠性\n\n消息可能丢，需补偿\n\n状态即真相，不易漏\n\n适用场景\n\n高并发电商、抢购\n\n中小系统、预约类业务\n\n实践中最稳的做法是两者结合：延迟队列负责及时关单，定时扫描作为兜底，每隔较长时间扫一遍漏网的超时订单。这样既快又不漏。\n\n#### 五、几个必须注意的坑\n\n支付回调和关单的竞态。支付平台的回调可能晚于关单时间到达。关单时如果订单已支付成功（回调刚到），要能识别——可以用支付平台的订单查询接口二次确认，或者设计一个短暂的保护窗口。\n\n库存回补的幂等。库存回补操作要有流水记录，同一订单的回补只能发生一次，否则重复退库存会造成超卖。\n\n超时时间要按业务定。普通下单 15 到 30 分钟，预约类业务可能几小时甚至一天。时间写死在系统里不灵活，应做成可配置。\n\n关单要留痕。记录关单原因、时间，便于客服解释和后续对账。\n\n青海青帝信息科技有限公司在本地门店的预约和电商类项目里，通常按业务规模选方案：单量小的用定时扫描足够，单量大的才上延迟队列，并且一律保留定时扫描做兜底——因为对商家来说，库存被无效占用比关单晚几分钟更麻烦。\n\n#### 六、支付回调与关单的竞态处理\n\n前面提到支付回调可能晚于关单时间到达，这里给出具体的处理代码。核心思路是用状态条件更新做抢占：谁先把订单从待支付改成就绪状态，谁生效；没抢到的那一方走各自的后置流程。\n\n代码语言：txt\n\nAI代码解释\n\n复制\ndef on_pay_callback(order_id, trade_no):\n    \"\"\"支付回调：用状态条件更新抢占关单\"\"\"\n    changed = db.execute(\n        \"UPDATE orders SET status='PAID', trade_no=? \"\n        \"WHERE order_id=? AND status='PENDING'\",\n        (trade_no, order_id))\n    if changed == 0:\n        # 订单已被关单，走原路退款，并记录异常流水\n        refund_by_trade(trade_no)\n        db.execute(\"INSERT INTO pay_exception(order_id,trade_no,reason) \"\n                   \"VALUES(?,?,'late_callback')\", (order_id, trade_no))\n        return False\n    db.execute(\"INSERT INTO pay_log(order_id,trade_no,type) \"\n               \"VALUES(?,?,'PAY_SUCCESS')\", (order_id, trade_no))\n    return True\n兜底扫描的执行频率也要设计好。扫得太勤会增加数据库压力，扫得太疏则补偿不及时。一个可行的做法是分级：延迟队列正常时限内不扫描，只在队列延迟明显（比如超过预期时间还没消费完）时才启动补偿扫描，把数据库压力留给真正需要兜底的时候。\n\n代码语言：txt\n\nAI代码解释\n\n复制\n# 补偿扫描：只处理明显超时、且延迟队列可能漏掉的订单\ndef compensate_scan(minutes=60, batch=200):\n    deadline = datetime.now() - timedelta(minutes=minutes)\n    last_id = 0\n    while True:\n        rows = db.query(\n            \"SELECT order_id FROM orders \"\n            \"WHERE status='PENDING' AND created_at<? AND order_id>? \"\n            \"ORDER BY order_id LIMIT ?\",\n            (deadline, last_id, batch))\n        if not rows:\n            break\n        for r in rows:\n            # 二次确认：查支付平台，避免误关已支付订单\n            if not payment_query_paid(r.order_id):\n                consume_order_timeout(r.order_id)\n        last_id = rows[-1].order_id\n补偿扫描里加了支付平台的二次确认，是因为延迟队列和定时扫描可能在极端情况下同时触发，二次确认能兜住最后一道关。\n\n这样处理后，无论回调和关单谁先到，结果都确定：支付先到就关不掉单，关单先到就自动退款。用户不会遇到钱付了订单却没了的情况，商家也不会白白损失库存。\n\n#### 七、小结\n\n超时关单的核心是状态机加幂等：用状态条件更新保证并发安全，用事务保证关单和退库存一起成功，用二次校验保证消息只是提醒、状态才是真相。延迟队列求快，定时扫描求稳，两者结合最可靠。把这几条做对，就不会再出现钱付了单却没了这类尴尬。\n\n原创声明：本文系作者授权腾讯云开发者社区发表，未经许可，不得转载。\n\n如有侵权，请联系 cloudcommunity@tencent.com 删除。\n\n评论\n\n登录后参与评论\n\n暂无评论\n\n推荐阅读\n\n目录\n\nWorkBuddy 频道\n\n加入 WorkBuddy 官方频道\n\n产品动态、实战教程、答疑交流，与开发者一起用AI干活\n进入频道\n交个朋友\n\n加入腾讯云官网粉丝站\n\n蹲全网底价单品 享第一手活动信息\n\n加入讨论\n的问答专区 >\n腾讯先锋TDP成员擅长2个领域\n\n领券"


## 运行记录

- 任务状态：completed
- 模型调用次数：5
- 研究轮数：2
- 搜索次数：1
- 网页读取次数：1
- 本地检索次数：3
- API 返回用量（Embedding 不计入）：[{"call": 1, "usage": {"prompt_tokens": 105, "completion_tokens": 47, "total_tokens": 152, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 105}, "model": "deepseek-flash"}, {"call": 2, "usage": {"prompt_tokens": 729, "completion_tokens": 143, "total_tokens": 872, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 217}, "model": "deepseek-flash"}, {"call": 3, "usage": {"prompt_tokens": 4944, "completion_tokens": 139, "total_tokens": 5083, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 4432}, "model": "deepseek-flash"}, {"call": 4, "usage": {"prompt_tokens": 9055, "completion_tokens": 1546, "total_tokens": 10601, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 9055}, "model": "deepseek-flash"}, {"call": 5, "usage": {"prompt_tokens": 7403, "completion_tokens": 2174, "total_tokens": 9577, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 7403}, "model": "deepseek-flash"}]
