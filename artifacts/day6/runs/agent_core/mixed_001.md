# ResQ 预约链路中 Redis 锁与 MySQL 事务职责边界调研报告

## 核心结论

1. **Redis 锁在 ResQ 中承担“并发互斥”而非“正确性兜底”。** 锁键为 `resq:lock:slot:` + slotId，同一时隙竞争同一把锁，不同 slotId 使用不同锁，`tryLock(2, TimeUnit.SECONDS)` 最多等待两秒，且未显式指定 leaseTime，不能解读为固定两秒租约。其定位是“多实例访问共享时隙时降低并发竞争”，明确不替代 MySQL 条件更新、事务和唯一索引；即使绕过锁，数据库仍需阻止重复占用，不能声称仅靠锁就保证所有故障情况下不超卖 [S1][S3]。

2. **MySQL 事务承担“数据一致性兜底”，以条件 SQL + 事务 + 唯一约束为核心。** 预约创建在事务中重新检查 requestId，以条件 SQL 将 AVAILABLE 且 slot_end > NOW(3) 的时隙更新为 RESERVED，受影响行数必须为 1；随后插入 PENDING 预约，插入失败会回滚时隙抢占。受影响行数与唯一约束共同构成最终一致性边界 [S2]。

3. **幂等的最终依据在数据库，不在 Redis。** `request_id` 唯一约束是最终幂等依据，Redis SUCCESS 不是唯一真相；重试查询走 MySQL，仅当 userId 与 slotId 都一致时复用，否则抛冲突 [S4]。

4. **两者不是分布式原子事务。** 资料明确说明 Redis 和 MySQL 未形成分布式原子事务，特定 Redis/Redisson 连接或超时异常改走 MySQL 兜底分支，依赖条件 SQL、事务和 request_id 唯一约束；不能把所有异常解释为成功 [S5]。

5. **公开技术资料的通用原理与 ResQ 事实方向一致，但不能据此推断私有实现。** 公开资料强调锁只保证临界区互斥、不保证业务结果正确，需同时改多表或依赖唯一约束时应交给数据库约束与事务 [S7]。这一点与 ResQ 本地原文的定位一致，但 ResQ 的具体锁粒度、等待时间、状态机等私有规则均以本地原文为准，通用资料不作为其实现依据。

## 技术比较

| 维度 | Redis 分布式锁（ResQ） | MySQL 事务（ResQ） |
| --- | --- | --- |
| 保障目标 | 降低同一时隙的并发竞争，实现临界区互斥 [S1][S3] | 保证时隙抢占、预约插入、状态更新的数据一致性 [S2][S6] |
| 粒度 | 按时隙加锁，键为 `resq:lock:slot:` + slotId，同一时隙同一把锁 [S3] | 覆盖 `ReservationService.create` 内的条件更新与插入，由 Spring 代理管理事务 [S2][S3] |
| 关键机制 | Redisson 锁，`tryLock(2, TimeUnit.SECONDS)`；未显式设置 leaseTime [S3] | 条件 SQL（AVAILABLE 且 slot_end > NOW(3) 更新为 RESERVED，受影响行数必须为 1）、插入失败回滚、request_id 唯一约束 [S2][S4] |
| 是否可作正确性兜底 | 否，明确不替代条件更新、事务和唯一索引 [S1] | 是，绕过锁时数据库仍需阻止重复占用 [S1] |
| 故障兜底 | 特定 Redis/Redisson 连接或超时异常走 MySQL 兜底分支 [S2][S5] | 条件 SQL、事务、唯一约束共同兜底；数据库非原子更新缓存 [S5][S6] |
| 幂等依据 | Redis SUCCESS 仅为请求状态，非唯一真相 [S4] | `request_id` 唯一约束为最终幂等依据 [S4] |
| 跨资源原子性 | Redis 与 MySQL 不构成分布式原子事务 [S5] | 仅覆盖单个数据库事务范围；缓存与数据库也不是原子更新 [S6] |

**协同方式：** 新请求先登记 Redis PROCESSING，再获取对应时隙的 Redisson 锁；持锁后调用独立 `ReservationService.create`，由 Spring 代理管理数据库事务；finally 中仅在拿到锁且当前线程持有时解锁，并保留原始业务异常 [S2][S3]。锁的作用是收窄并发窗口，事务与约束的作用是在窗口内和绕过窗口时都保证数据正确。

**需要区分的两个时刻：** 创建流程中“登记提交后缓存删除，发布应用事件”属于事务内发布应用事件 [S2]；“Spring 提交后事件监听器负责发送通知和超时消息”属于提交后监听器发送消息 [S2][S6]。二者不应合并为同一时刻，且当前发送失败存在既有可靠性边界，不能宣称端到端消息不丢失 [S2][S6]。

## 局限性

- **锁租约语义未证实：** 资料只说明未显式指定 leaseTime、不能误读为固定两秒租约，但未给出实际租约时长或续期行为，故锁在持锁期间过期后的具体行为本次证据不足 [S3]。
- **确认竞争的详细边界未证实：** 资料明确称“确认竞争的更详细边界仍以现有代码和审计记录为准”，本次未获得该项细化证据 [S6]。
- **取消/超时等状态的缓存副作用未记载：** 现有资料仅记载“缓存与数据库也不是原子更新”，未记载取消或超时操作是否触发缓存失效等具体副作用，不能由相似操作推导 [S6]。
- **消息可靠性边界：** 仅记载发送失败存在既有可靠性边界，RabbitMQ 延迟消息与到期扫描共同触发超时处理，扫描为补偿，不能扩大为所有 MQ 事件的可靠投递保证 [S6]。
- **业务范围外事实不足：** 当前为 Spring Boot 单体资源时隙预约后端，资料中没有计费、支付或真实 GPU 任务调度实现的证据，不能据通用技术资料编造这些私有规则 [S5]。
- **公开资料仅作原理参考：** 公开资料为第三方博客，其“锁只保护互斥、不保护正确性”等观点用于通用原理对照，不构成 ResQ 私有实现证据 [S7]。

引用编号已核对。结论是否得到原文支持仍需核查。

## 来源列表

- [S1] 本地 `03_Redis分布式锁.md` — ResQ Redis 分布式锁与 MySQL 兜底 > 分布式锁解决的问题；Chunk `3a2ee5986c072ed1327e6f854bbdb1adeb3d070c0896a2cd60b79c6118101db1`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:10.729472+00:00）

  原文快照："锁在多实例访问共享时隙时降低并发竞争；它不替代 MySQL 条件更新、事务和唯一索引。即使绕过锁，数据库仍需阻止重复占用。不能声称仅靠锁保证所有故障情况下不超卖。"

- [S2] 本地 `01_预约请求链路.md` — ResQ 预约请求完整处理链路 > 源码依据 1：reservation-flow；Chunk `f5cdc832255093d65701f0818f68ebb7676a9e3bda903f9d9dc430a77cd78926`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:10.729483+00:00）

  原文快照："来源：`docs/reservation-flow.md`，第 1—37 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。\n\n```markdown\n# 预约业务流程\n\n本说明以当前 src/main 下的 Controller、Service、Mapper 和事务实现为准。早期内存模型与事务设计原文已归档，见 [学习归档索引](learning-archive.md)。\n\n## 创建预约\n\n1. JWT 拦截器校验身份，Controller 取得服务端用户 ID，校验 slotId 与 X-Request-Id。\n2. ReservationLockService 先从 MySQL 查询合法重试；新请求执行用户限流、登记 Redis PROCESSING，再获取对应时隙的 Redisson 锁。\n3. ReservationService.create 在事务中重新检查 requestId，以条件 SQL 把 AVAILABLE 且 slot_end > NOW(3) 的时隙更新为 RESERVED。受影响行数必须为 1。\n4. 插入 PENDING 预约并设置 expireAt；插入失败会回滚时隙抢占。登记提交后缓存删除，发布应用事件。\n5. 返回事务服务后更新 Redis SUCCESS。幂等请求仍以 MySQL 记录为最终依据；部分 Redis/Redisson 连接故障使用既有 MySQL 兜底分支。\n\nSpring 提交后事件监听器负责发送通知和超时消息。当前发送失败存在既有可靠性边界，不能据此宣称端到端消息不丢失。"

- [S3] 本地 `03_Redis分布式锁.md` — ResQ Redis 分布式锁与 MySQL 兜底 > 锁的粒度与调用方式；Chunk `f8603a46774380e97d66dee72cfc516d9a4962bb0439aa9042ff515884bb7303`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:10.729499+00:00）

  原文快照："ReservationLockService.createWithSlotLock 使用 resq:lock:slot: 加 slotId 作为 Redisson 锁键。同一时隙竞争同一把锁，不同 slotId 使用不同锁。tryLock(2, TimeUnit.SECONDS) 等待最多两秒；没有显式指定 leaseTime，不可误读为固定两秒租约。\n持锁后调用独立 ReservationService.create，事务由 Spring 代理管理。finally 中只在拿到锁且当前线程持有时解锁；清理异常要保留原始业务异常。"

- [S4] 本地 `05_requestId幂等.md` — ResQ requestId 幂等机制与 Redis 请求状态 > requestId 的身份与最终依据；Chunk `8ddaa17c77ad92b4275ba7b005add6c080de0af8e3af0e70348f08370427bc5b`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:12.395636+00:00）

  原文快照："requestId 非空且最长 100 字符。ReservationService.findExistingForRetry 查 MySQL，已有记录仅在 userId 与 slotId 都一致时复用；不同用户或时隙复用同一 requestId 抛冲突。数据库 request_id 唯一约束是最终幂等依据，Redis SUCCESS 不是唯一真相。"

- [S5] 本地 `01_预约请求链路.md` — ResQ 预约请求完整处理链路 > 失败边界与事实范围；Chunk `80ea262a878ef589a37c10f9f335d9efaf63bfbf6f4949af9cfcf88350d4a052`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:12.395647+00:00）

  原文快照："特定 Redis/Redisson 连接或超时异常走 MySQL 兜底，依赖条件 SQL、事务和 request_id 唯一约束。不能把所有异常都解释为成功，也不能说 Redis 和 MySQL 形成分布式原子事务。\n当前是 Spring Boot 单体资源时隙预约后端。知识库没有计费、支付或真实 GPU 任务调度实现的证据，不可据通用技术资料编造这些私有规则。"

- [S6] 本地 `01_预约请求链路.md` — ResQ 预约请求完整处理链路 > 源码依据 1：reservation-flow；Chunk `3e4e9b7286276656e31216e0780a4a0a44015497431d6a0a356674fe871c674d`；项目 ResQ；版本 `resq-4384437-day5-v1`（获取时间 2026-12-07T10:45:12.395650+00:00）

  原文快照："事件监听器负责发送通知和超时消息。当前发送失败存在既有可靠性边界，不能据此宣称端到端消息不丢失。缓存与数据库也不是原子更新。\n\n## 状态变化\n\n| 入口 | 条件与结果 |\n| --- | --- |\n| 创建 | 可预约时隙被抢占后，插入 PENDING |\n| 确认 | 本人、PENDING 且 expire_at > NOW(3)，条件更新为 CONFIRMED |\n| 取消 | 本人、PENDING，条件更新为 CANCELLED，再释放 RESERVED 时隙；整段使用一个事务 |\n| 超时 | PENDING 且 expire_at <= NOW(3)，条件更新为 EXPIRED 并释放时隙 |\n\n重复取消、确认后取消或状态竞争导致条件更新失败，返回 409，不能再次释放新预约占用的时隙。真正的释放失败继续返回安全的 500 并回滚。确认竞争的更详细边界仍以现有代码和审计记录为准。\n\nRabbitMQ 延迟消息与到期扫描共同触发超时处理；扫描用于补偿，不能据此扩大为所有 MQ 事件的可靠投递保证。历史预约会保留，不能通过简单 UNIQUE(slot_id) 限制全部历史。\n\n## 证据与测试\n\n- ReservationHttpContractTest：请求参数与响应契约。\n- ReservationServiceTest：期限、事件、影响行数与异常分支。"

- [S7] 分布式锁别当事务用：只保护互斥，不保护正确性 — https://bbs.huaweicloud.com/blogs/525223（获取时间 2026-12-07T10:45:25.321160+00:00）

  原文快照："云宝助手\n\n懂您的AI助手，欢迎体验！\n\n领取专属推广\n\n邀请您成为开发者平台“推广大使”\n\n方式一：微信扫一扫分享\n\n方式二：专享链接分享\n\n复制链接\n\n数据开小差，请稍后再试\n\n冒泡提示\n\n# 分布式锁别当事务用：只保护互斥，不保护正确性\n\n举报\n\nyd_216508571 发表于 2026/11/11 01:07:21 2026/11/11\n\n108 0 0\n\n【摘要】 网上常见的写法是：抢到 Redis 锁就改库存、改状态、再调下游，锁释放后就算成功。看起来互斥了，实际只保证「同一时刻只有一个线程在跑」，并不保证业务结果正确。锁解决的是并发冲突，不是原子性。进程在持锁期间崩溃、锁过期后业务还在写、或者下游成功但本地没写完，对端已经发生了不可逆的副作用。这时再拿到锁的线程，看到的往往是一份半成品数据，继续往下做只会把错误写得更死。我现在把锁的职责收得很窄：只...\n\n网上常见的写法是：抢到 Redis 锁就改库存、改状态、再调下游，锁释放后就算成功。看起来互斥了，实际只保证「同一时刻只有一个线程在跑」，并不保证业务结果正确。\n\n锁解决的是并发冲突，不是原子性。进程在持锁期间崩溃、锁过期后业务还在写、或者下游成功但本地没写完，对端已经发生了不可逆的副作用。这时再拿到锁的线程，看到的往往是一份半成品数据，继续往下做只会把错误写得更死。\n\n我现在把锁的职责收得很窄：只保证临界区互斥，不把「改数据 + 调远程 + 发消息」整段塞进锁里。能放进数据库事务的状态变更，就放进事务；需要远程调用的，改用幂等键或状态机，让重试可以安全再走一遍。\n\n具体三条：\n\n第一，锁的持有时间要短，并且必须带过期和唯一持有者标识。续期只服务仍在工作的持有者，过期后不能默认自己还拥有锁。别人已经进入临界区时，旧持有者再写就是在破坏互斥。\n\n第二，锁外的操作必须可重试。扣库存、创建订单、通知下游，都用业务幂等键；如果下游已经成功，再进来的请求只返回上次结果，不要再扣一次。锁抢失败时要排队或快速失败，而不是把错误当成「没做过」。\n\n第三，不要用锁代替事务隔离。需要同时改几张表、或必须和唯一约束一起成立的，交给数据库约束和事务。锁可以减少碰撞，但碰撞发生时，最终还是要靠约束和回滚把数据拉回一致，而不是假设「拿到锁就一定能写对」。\n\n排障时我也先问三个问题：锁过期时业务有没有还在写；重试有没有绕过幂等键再执行副作用；失败路径有没有把锁释放掉却留下中间状态。这三处比纠结用哪种锁实现更常出问题。\n\n分布式锁是互斥工具，不是正确性保证。把它当成事务用，故障时最难查，也最容易在重试里把一次失败放大成一次错账。\n\n推荐\n\n华为开发者空间发布\n\n让每位开发者拥有一台云主机\n\n- 点赞\n- 收藏\n- 关注作者\n\n评论（0）\n\n0/1000\n\n抱歉，系统识别当前为高风险访问，暂不支持该操作\n\n### 全部回复\n\n上滑加载中\n\n### 设置昵称\n\n在此一键设置昵称，即可参与社区互动！\n\n*长度不超过10个汉字或20个英文字符，设置后3个月内不可修改。\n\n*长度不超过10个汉字或20个英文字符，设置后3个月内不可修改。\n\nAI 开发者空间\n\n开箱即用，Token限免！"


## 运行记录

- 任务状态：completed
- 模型调用次数：5
- 研究轮数：2
- 搜索次数：1
- 网页读取次数：1
- 本地检索次数：2
- API 返回用量（Embedding 不计入）：[{"call": 1, "usage": {"prompt_tokens": 115, "completion_tokens": 58, "total_tokens": 173, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 115}, "model": "deepseek-flash"}, {"call": 2, "usage": {"prompt_tokens": 750, "completion_tokens": 114, "total_tokens": 864, "prompt_tokens_details": {"cached_tokens": 512}, "prompt_cache_hit_tokens": 512, "prompt_cache_miss_tokens": 238}, "model": "deepseek-flash"}, {"call": 3, "usage": {"prompt_tokens": 3179, "completion_tokens": 134, "total_tokens": 3313, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 3179}, "model": "deepseek-flash"}, {"call": 4, "usage": {"prompt_tokens": 5695, "completion_tokens": 1229, "total_tokens": 6924, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 5695}, "model": "deepseek-flash"}, {"call": 5, "usage": {"prompt_tokens": 4030, "completion_tokens": 1409, "total_tokens": 5439, "prompt_tokens_details": {"cached_tokens": 0}, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 4030}, "model": "deepseek-flash"}]
