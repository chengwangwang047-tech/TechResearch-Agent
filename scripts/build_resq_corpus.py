"""Rebuild the reviewed Day 5 corpus from a fixed, clean ResQ checkout."""
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESQ = Path('/home/colaminos/resq')
COMMIT = '4384437e26c6cdb9231d3b7901abf07ae8a4832a'
VERSION = 'resq-4384437-day5-v1'
J = 'src/main/java/com/resq/'
S = J + 'service/'
M = 'src/main/resources/mapper/ReservationMapper.xml'

# Reviewed explanations; all business statements are tied to source excerpts below.
DOCS = [
('01_预约请求链路.md', 'ResQ 预约请求完整处理链路', '''
## 创建预约的调用顺序
JWT 拦截器提供受信任的用户身份，ReservationController 校验 slotId、X-Request-Id，调用 ReservationLockService.create。
锁服务先查 MySQL 合法重试；已有预约直接返回。新请求经过用户限流、Redis PROCESSING 登记、时隙 Redisson 锁，再调用独立的 ReservationService 事务代理。
事务中再次查 requestId，条件抢占 AVAILABLE 且未结束的时隙，插入 PENDING 预约并设置 expireAt；登记提交后缓存失效，发布 ReservationCreatedEvent。
事务返回后尝试把 Redis PROCESSING 更新为 SUCCESS。MySQL 已成功时，Redis SUCCESS 更新失败只记录日志，不把已成功预约改成失败。
## 失败边界与事实范围
特定 Redis/Redisson 连接或超时异常走 MySQL 兜底，依赖条件 SQL、事务和 request_id 唯一约束。不能把所有异常都解释为成功，也不能说 Redis 和 MySQL 形成分布式原子事务。
当前是 Spring Boot 单体资源时隙预约后端。知识库没有计费、支付或真实 GPU 任务调度实现的证据，不可据通用技术资料编造这些私有规则。
''', [('docs/reservation-flow.md',None,None)]),
('02_确认与超时取消.md', 'ResQ 待确认预约、确认与超时取消机制', '''
## PENDING 与确认截止时间
ReservationService.create 使用同一个截断到秒的 now 创建预约，设置 status=PENDING，expireAt=now.plusSeconds(confirmTimeoutSeconds)。确认期限配置默认值为 600 秒，不能把默认值说成任意部署的固定值。
## 用户确认预约
ReservationService.confirm 先查询并校验本人归属；已经 CONFIRMED 直接返回。确认 SQL 要求 id、user_id 匹配，status=PENDING，expire_at 非空且 expire_at > NOW(3)，才更新为 CONFIRMED。失败后重新读状态，若仍非 CONFIRMED 则抛预约冲突。
## 超时取消与主动取消的区别
自动超时实际状态是 EXPIRED，主动取消是 CANCELLED。expireIfPendingAndDue 仅把到期且仍 PENDING 的预约更新为 EXPIRED。影响行数为 0 时返回 false，不能释放时隙。更新成功后在同一事务释放 RESERVED 时隙；释放失败抛异常回滚，提交后失效缓存。
主动 cancel 也先校验本人，PENDING -> CANCELLED 成功后才释放时隙，整个方法使用事务。确认后的预约不能按此分支取消。
## 触发与补偿
RabbitMQ TTL 到期转死信队列，消费者调用超时业务；ReservationExpirationScheduler 默认每轮完成后等待 60000 毫秒扫描，首次默认等待 10000 毫秒，每批最多 100 条。MQ 和补偿扫描都以数据库状态条件约束重复触发。
''', [(S+'ReservationService.java','    public Reservation confirm(', '    /**\n     * Day20：系统自动过期预约。'),(M,'     <!-- Day20：只有已到期的 PENDING','     <!-- Day20：定时补偿')]),
('03_Redis分布式锁.md', 'ResQ Redis 分布式锁与 MySQL 兜底', '''
## 锁的粒度与调用方式
ReservationLockService.createWithSlotLock 使用 resq:lock:slot: 加 slotId 作为 Redisson 锁键。同一时隙竞争同一把锁，不同 slotId 使用不同锁。tryLock(2, TimeUnit.SECONDS) 等待最多两秒；没有显式指定 leaseTime，不可误读为固定两秒租约。
持锁后调用独立 ReservationService.create，事务由 Spring 代理管理。finally 中只在拿到锁且当前线程持有时解锁；清理异常要保留原始业务异常。
## 分布式锁解决的问题
锁在多实例访问共享时隙时降低并发竞争；它不替代 MySQL 条件更新、事务和唯一索引。即使绕过锁，数据库仍需阻止重复占用。不能声称仅靠锁保证所有故障情况下不超卖。
## 明确的兜底分支
createWithSlotLockOrFallback 只捕获 Redisson RedisConnectionException 与 RedisTimeoutException，转到 createWithoutRedis。普通锁竞争失败抛 ReservationBusyException，不等于 Redis 故障。MySQL 兜底保留 requestId 历史查询及条件更新。
''', [(S+'ReservationLockService.java','    private Reservation createWithSlotLock(', '    /**\n     * Day18：MySQL 兜底流程。')]),
('04_MySQL事务与条件更新.md', 'ResQ MySQL 事务、时隙条件更新与状态流转', '''
## 原子抢占时隙
ResQ 按时隙状态抢占资源，不是一个总库存数字。reserveSlotIfAvailable 执行 UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)。影响行数必须等于 1，否则预约冲突。
## 同一个数据库事务
ReservationService.create 标记 @Transactional，抢占时隙与插入 PENDING 预约在同一事务内。插入失败或没有回填主键抛异常，回滚抢占。应用事件与缓存失效登记发生在该业务链路中，但 Redis/MQ 发送与 MySQL 不是一个原子提交。
## 释放必须基于本次状态转换成功
cancel 仅当本人 PENDING -> CANCELLED 成功才释放 RESERVED 时隙。expireIfPendingAndDue 仅当 PENDING -> EXPIRED 成功才释放。释放更新行数不为 1 抛异常回滚，不能在重复取消时释放新预约的资源。
## 时隙与预约状态不同
时隙 AVAILABLE -> RESERVED，取消或过期成功后 RESERVED -> AVAILABLE。预约 PENDING -> CONFIRMED/CANCELLED/EXPIRED。确认预约不释放时隙，历史预约记录保留，不能给历史全部 slot_id 加简单唯一约束。
''', [(M,'     <!-- TODO(D13-CONFLICT):','     <!-- 不填空')]),
('05_requestId幂等.md', 'ResQ requestId 幂等机制与 Redis 请求状态', '''
## requestId 的身份与最终依据
requestId 非空且最长 100 字符。ReservationService.findExistingForRetry 查 MySQL，已有记录仅在 userId 与 slotId 都一致时复用；不同用户或时隙复用同一 requestId 抛冲突。数据库 request_id 唯一约束是最终幂等依据，Redis SUCCESS 不是唯一真相。
## Redis PROCESSING 与 SUCCESS
ReservationRequestStateStore 的键是 request:requestId。PROCESSING 值包含 ownerToken、userId、slotId，SET NX 登记，TTL 为三分钟。SUCCESS 值包含 reservationId、userId、slotId，TTL 为二十四小时。ownerToken 是每次处理生成的 UUID。
## 所有者校验与结果不确定
markSuccess 和 releaseProcessing 使用 Lua 比较完整 PROCESSING 值，匹配当前所有者后才设置 SUCCESS 或删除。MySQL 可能已经提交时要先回查，不能盲目删除 PROCESSING 或直接重复创建；无法确认时保留原异常与 TTL。
重复键异常处理在 ReservationService 事务代理退出并完成回滚后回查历史，避免在已经失败的事务内假装恢复。
''', [(S+'ReservationService.java','    public Reservation findExistingForRetry(', '    @Transactional'),(J+'cache/ReservationRequestStateStore.java','    // 3. 只有当前所有者','\n    // 4.')]),
('06_RabbitMQ延迟与消费幂等.md', 'ResQ RabbitMQ TTL 死信延迟消息与消费幂等', '''
## 延迟不是插件实现
ReservationTimeoutMqConfig 使用持久化 DirectExchange 和队列：等待队列设置消息 TTL 与死信交换机、路由键，到期后进入超时消费队列。等待队列与 routing key 按 confirmTimeoutSeconds 生成版本化名称，与预约确认期限共用配置项，默认 600 秒。
## 事务提交后发送与可靠性边界
ReservationTimeoutPublisher 使用 AFTER_COMMIT 的事务事件监听器，只对 PENDING 创建事件发送持久化 JSON 消息。异常捕获后写日志，不能据此宣称有 Outbox、所有消息必达或端到端 exactly-once。到期数据库扫描补偿预约过期，不能扩大成所有 MQ 事件的可靠投递。
## eventId 消费幂等
事件类型 RESERVATION_EXPIRE，eventId 必须等于 reservation-expire- 加 reservationId。消费事务先检查是否过早到达，若仍 PENDING 且未到期返回 NOT_YET_DUE，不插入完成记录。否则插入 mq_consume_record，再调用 expireIfPendingAndDue；两者在事务中。
相同 eventId 的唯一约束冲突在事务退出回滚后被消费者处理；正常返回由 Spring AMQP AUTO 模式 ACK。状态条件更新也阻止重复释放。失败重试和隔离队列不能被描述成无限自动恢复。
''', [(S+'ReservationTimeoutConsumeService.java','    @Transactional',None),(J+'config/ReservationTimeoutMqConfig.java','        // 根据期限生成','\n        @Bean')]),
('07_候补与资源状态.md', 'ResQ 候补队列、排名与资源状态', '''
## 入队条件
WaitlistService.join 校验 slotId 与 userId 均为正数，查询 MySQL 时隙。只允许 status=RESERVED 且 slotEnd 晚于当前时间的时隙加入候补。不存在时隙抛异常，AVAILABLE 时隙无需候补。
## Lua 原子排队与去重
waitlist_join.lua 先 ZSCORE 判断是否已在队列；已有用户返回 0 且不改变排名。新用户 INCR 序号，以序号作为 ZSet score，ZADD NX 加入。等待集合和序号键都设置与时隙剩余时间对应的 TTL。
候补键为 resq:waitlist:slot:slotId，序号键为 resq:waitlist:seq:slotId。按递增序号先到先排。查询 ZRANK 是零起始，展示时加一。
## 当前范围和信息缺口
当前已实现加入与查询候补排名。现行 WaitlistService 未实现取消预约后的自动递补、VIP 优先级或多级配额。不得由 ZSet 数据结构推出已有自动递补。没有找到“VIP 用户候补是否有优先权及具体加权公式”的实现证据。
''', [(S+'WaitlistService.java','    // 查询当前用户候补状态','    private ResourceSlot requireSlot'),('src/main/resources/lua/waitlist_join.lua',None,None)]),
('08_缓存与限流.md', 'ResQ 缓存、限流与工程一致性边界', '''
## 时隙缓存
ResourceSlotCache 键为 resource:resourceId:slots:date。null 是 miss，空列表 [] 仍是 hit。使用 Spring ObjectMapper 保留时间类型支持。TTL 五分钟，加 0 到 60 秒随机抖动，缓解同时过期；不能声称解决所有缓存一致性问题。
## 提交后失效与有界重试
ResourceSlotCacheInvalidator 在真实事务且同步可用时注册 afterCommit 删除缓存，否则立即删除。删除失败加入进程内 ConcurrentLinkedQueue；每次调度最多处理 100 个，默认每轮结束后等待五秒，最多三次后台重试。队列不持久，进程重启丢失，TTL 兜底；数据库与缓存更新非原子。
## 用户级固定窗口限流
ReservationRateLimiter 用用户 ID 与当前自然分钟编号构造键 rate:reservation:user:userId:minute。Lua 执行检查计数、INCR、首次 EXPIRE，键 TTL 120 秒，默认每分钟上限十次。是自然分钟固定窗口，不是滑动窗口或令牌桶。
已完成的 MySQL 合法重试在限流前返回，新预约尝试才执行限流。特定 Redis 连接失败或超时跳过本次限流，保留业务降级；不能声称 Redis 故障仍严格执行分布式配额。
''', [('src/main/resources/lua/reservation_rate_limit.lua',None,None),(J+'cache/ResourceSlotCacheInvalidator.java','    public void retryFailedEvictions()',None)])
]


def main():
    if subprocess.check_output(['git','rev-parse','HEAD'],cwd=RESQ,text=True).strip()!=COMMIT:
        raise SystemExit('ResQ revision changed; review corpus before rebuilding')
    if subprocess.check_output(['git','status','--porcelain'],cwd=RESQ,text=True).strip():
        raise SystemExit('ResQ has unreviewed changes; refusing automatic corpus rebuild')
    sources={}
    root=ROOT/'knowledge/resq'
    root.mkdir(parents=True,exist_ok=True)
    for filename,title,explanation,extracts in DOCS:
        content=f'# {title}\n\n项目：ResQ；语料版本：{VERSION}。以下描述以固定提交 `{COMMIT}` 的源码为依据；不是生产运行或性能保证。\n\n'+explanation.strip()+'\n'
        for index,(source,start,end) in enumerate(extracts,1):
            path=RESQ/source
            text=path.read_text(encoding='utf-8')
            a=text.index(start) if start else 0
            b=text.index(end,a) if end else len(text)
            first,last=text[:a].count('\n')+1,text[:b].count('\n')+1
            lang='java' if source.endswith('.java') else 'xml' if source.endswith('.xml') else 'lua' if source.endswith('.lua') else 'markdown'
            content+=f'\n## 源码依据 {index}：{path.stem}\n\n来源：`{source}`，第 {first}—{last} 行，提交 `{COMMIT}`。\n\n```{lang}\n{text[a:b].strip()}\n```\n'
            sources[source]={'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        (root/filename).write_text(content,encoding='utf-8')
    ddl=RESQ/'deploy/init/01-schema.sql'
    sources['deploy/init/01-schema.sql']={'sha256':hashlib.sha256(ddl.read_bytes()).hexdigest(), 'role':'request_id and event_id UNIQUE constraints independently verified'}
    manifest={'project':'ResQ','version':VERSION,'source_commit':COMMIT,'source_root':str(RESQ),
              'review_document':'/mnt/c/Users/colaminos/Desktop/ResQ_源码深度分析与面试复习报告.md',
              'source_files':sources,'documents':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.glob('*.md'))},
              'missing_rule_for_task_c':'VIP 用户候补优先权及具体加权公式；现行候补实现只有递增序号'}
    (ROOT/'knowledge/manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Built {len(DOCS)} reviewed Markdown documents at {root}')


if __name__=='__main__': main()
