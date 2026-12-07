"""Source-reviewed v1 labels, frozen before the first retrieval experiment.

Indices refer to the preserved Day 5 chunk order, never to retrieval results.
Run with a new output/version to amend labels; existing labels are not overwritten.
"""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from evaluation.dataset import DEFAULT_CASES, load_cases, load_manifest
from evaluation.storage import ROOT, digest, write_json

PUBLIC = {
    "redis_lock": {"url": "https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/",
        "title": "Redis Distributed Locks", "supported_assertions": [
            "锁的安全目标包括共享资源互斥；有效期、故障和部署假设限制其保证。",
            "释放前核对所有者随机值，防止删除后来持有者的锁。"],
        "checked_sections": ["Safety and Liveness Guarantees", "Correct Implementation with a Single Instance"]},
    "mysql_tx": {"url": "https://dev.mysql.com/doc/refman/8.4/en/commit.html",
        "title": "MySQL 8.4 START TRANSACTION, COMMIT, ROLLBACK", "supported_assertions": [
            "事务包含一组数据库操作；COMMIT 持久化当前事务改变，ROLLBACK 撤销当前事务改变。"],
        "checked_sections": ["15.3.1"]},
    "rabbit_dlx": {"url": "https://www.rabbitmq.com/docs/dlx", "title": "RabbitMQ Dead Letter Exchanges",
        "supported_assertions": ["消息 TTL 到期可触发死信重新发布；DLX 本身不能推出业务端到端 exactly-once。"],
        "checked_sections": ["What is a Dead Letter Exchange", "Safety"]},
    "redis_incr": {"url": "https://redis.io/docs/latest/commands/incr/", "title": "Redis INCR",
        "supported_assertions": ["INCR 对整数计数递增；官方限流模式结合时间分桶和 EXPIRE，复合步骤可用 Lua 组织。"],
        "checked_sections": ["Pattern: Rate limiter"]},
}

# case ID, category, style, question, complete/direct-or-partial supporting chunks, points, public refs
DEFINITIONS = [
 ("local_001", "local", "technical", "ResQ 从 X-Request-Id 到创建 PENDING 预约的完整调用顺序是什么？事务提交和 Redis SUCCESS 在什么位置？",
  [1, 3, 7, 20, 21, 26, 27], ["服务端身份与参数校验后进入 ReservationLockService。", "先查 MySQL 合法重试；新请求限流、PROCESSING、时隙锁。", "独立 ReservationService 事务重新查重、条件抢占并插入 PENDING/expireAt。", "登记提交后缓存失效，发布应用事件；事务返回后更新 Redis SUCCESS。", "MySQL 已成功时 SUCCESS 写入失败不应把成功预约改成失败。"], []),
 ("local_002", "local", "technical", "ResQ confirmIfPendingAndNotExpired 的 SQL 条件是什么？与超时 EXPIRED 及主动 CANCELLED 如何区分？",
  [4, 8, 9, 11, 12, 22, 23], ["本人、PENDING、expire_at 非空且大于 NOW(3) 才确认成 CONFIRMED。", "已 CONFIRMED 返回；条件更新失败重查，仍非 CONFIRMED 则冲突。", "自动到期终态 EXPIRED，主动取消终态 CANCELLED；确认不释放时隙。"], []),
 ("local_003", "local", "technical", "ResQ 的 Redisson 锁键粒度是什么？tryLock(2, TimeUnit.SECONDS) 是等待时间还是固定租约，如何解锁？",
  [14, 17], ["resq:lock:slot: 加 slotId，同一时隙共用锁。", "两秒是最长等待时间，没有显式指定 leaseTime，不能称固定两秒租约。", "finally 中获得锁且当前线程持有才解锁，持锁期间调用独立事务服务。"], []),
 ("local_004", "local", "technical", "ResQ requestId 幂等的最终依据是什么？PROCESSING、SUCCESS、ownerToken 和 Lua 比较各自起什么作用？",
  [26, 27, 28, 29, 30], ["MySQL request_id 唯一约束与合法历史查询为最终依据，userId/slotId 必须一致。", "PROCESSING 包含 ownerToken/userId/slotId，SET NX，TTL 三分钟；SUCCESS 包含预约及业务身份，TTL 二十四小时。", "Lua 核对完整 PROCESSING 所有者才改成功或删除。", "结果不确定先回查 MySQL，不能盲删 PROCESSING 或重复创建。"], []),
 ("local_005", "local", "technical", "ResQ RabbitMQ 超时消息用什么延迟方案？eventId 消费幂等、NOT_YET_DUE 与发送可靠性边界是什么？",
  [4, 10, 32, 33, 34, 35, 36], ["等待队列 TTL 加死信交换机/路由键，不是延迟插件；队列名随确认期限版本化。", "AFTER_COMMIT 为 PENDING 发送持久化 JSON，失败记日志，不能称 Outbox 或消息必达。", "RESERVATION_EXPIRE 的 eventId 为 reservation-expire- 加 reservationId；唯一消费记录与过期处理同事务。", "过早到达返回 NOT_YET_DUE，不插入完成记录；状态条件更新与到期扫描补偿重复/漏触发。"], []),
 ("local_006", "local", "technical", "ResQ ReservationRateLimiter 是固定窗口、滑动窗口还是令牌桶？键、默认限额、TTL 和合法重试路径是什么？",
  [1, 3, 46, 47], ["用户 ID 加自然分钟编号的固定窗口，不是滑动窗口或令牌桶。", "默认每分钟十次，键 TTL 120 秒，Lua 计数并首次 EXPIRE。", "MySQL 已完成的合法重试先返回，新预约尝试才限流。", "特定 Redis 连接/超时故障跳过限流，不能保证此时严格配额。"], []),
 ("local_007", "local", "colloquial", "ResQ 的待确认预约超时后，资源状态和候补分别如何处理？",
  [4, 9, 12, 22, 23, 40], ["到期且仍 PENDING 才更新 EXPIRED，未成功转换不能释放资源。", "同一事务将 RESERVED 时隙释放为 AVAILABLE，释放失败回滚，提交后失效缓存。", "当前候补只有加入与排名，没有超时后自动递补的实现证据，不能声称自动给队首创建预约。"], []),
 ("local_008", "local", "colloquial", "用户连点两次预约，拿同一个请求号再来，ResQ 怎么避免重复下单？把这个号换给另一个人或另一个时段行吗？",
  [1, 3, 26, 28, 29], ["按 requestId 查询 MySQL 历史，同用户同 slotId 才返回已有预约。", "不同用户或时隙复用请求号会冲突。", "数据库 request_id 唯一约束兜底；重复键回查需在失败事务退出回滚之后。"], []),
 ("local_009", "local", "colloquial", "如果预约时 Redis 连不上，ResQ 还能靠什么挡住同一位置被重复占用？只是没抢到锁也算这种故障吗？",
  [2, 15, 16, 17, 20, 24], ["指定 Redis/Redisson 连接或超时故障可走 MySQL 兜底。", "MySQL 条件更新、事务和 request_id 唯一约束仍负责正确性。", "普通锁竞争失败是 ReservationBusyException，不等于 Redis 故障。"], []),
 ("local_010", "local", "colloquial", "ResQ 已经把一个可用时段占住，随后写预约记录失败了，会不会一直占着？它怎样判断这个时段能不能抢？",
  [1, 3, 20, 21, 24], ["只抢 AVAILABLE 且 slot_end 大于 NOW(3) 的时隙，影响行数必须为一。", "抢占与插入 PENDING 在同一个 @Transactional 事务。", "插入失败或未回填主键抛异常，回滚时隙抢占。"], []),
 ("local_011", "local", "colloquial", "ResQ 什么情况下才能排候补？同一个人重复排队会不会插队，页面上的第几名怎么算？",
  [38, 39, 41, 42], ["只允许已 RESERVED 且尚未结束的有效时隙，AVAILABLE 无需候补。", "Lua 用 ZSCORE 去重，已有用户不改变原名次；新用户 INCR 序号做 ZSet score，先到先排。", "ZRANK 零起始，显示时加一；数据 TTL 对应时隙剩余时间。"], []),
 ("local_012", "local", "colloquial", "ResQ 把没时段的空列表也当缓存命中吗？改完数据库却暂时删不掉缓存怎么办，重启后重试还在吗？",
  [44, 45, 48, 49], ["null 才 miss，空列表仍 hit；TTL 五分钟加零到六十秒抖动。", "事务提交后删除，无有效事务同步时立即删除；失败入进程内队列。", "默认每轮五秒、每批最多一百、后台最多三次；队列不持久，重启丢失，TTL 兜底。"], []),
 ("mixed_001", "mixed", "technical", "结合 ResQ 的预约链路和公开技术资料，解释 Redis 锁与 MySQL 事务各自保障什么。",
  [1, 2, 3, 14, 15, 16, 17, 20, 21, 24], ["ResQ 时隙级 Redisson 锁降低多实例竞争，等待两秒不等于固定租约。", "数据库条件更新阻止重复占用；抢占与插入在事务中成功或回滚，request_id 约束幂等。", "Redis 锁不替代数据库事务，也不构成 Redis/MySQL 分布式原子提交；特定故障可降级。", "引用实际公开原文解释互斥与数据库 COMMIT/ROLLBACK，私有实现只能由本地证据支持。"], ["redis_lock", "mysql_tx"]),
 ("mixed_002", "mixed", "technical", "结合 RabbitMQ 官方资料和 ResQ，TTL 死信超时处理为什么还需要数据库扫描？能承诺端到端 exactly-once 吗？",
  [4, 10, 32, 33, 34, 35, 36], ["公开文档说明消息到期可死信重新发布；ResQ 为 TTL 等待队列加 DLX。", "提交后发布失败可能仅记日志，到期扫描补偿过期，不是所有 MQ 事件的投递保障。", "消费唯一 eventId 和条件更新限制重复副作用，不能据此承诺端到端 exactly-once。"], ["rabbit_dlx"]),
 ("mixed_003", "mixed", "technical", "结合 Redis 官方所有者校验示例和 ResQ，为什么不能只看 Redis SUCCESS 判断预约成功，清理 PROCESSING 又为何要比较 ownerToken？",
  [1, 3, 26, 27, 28, 29, 30], ["MySQL 历史与 request_id 唯一约束是最终依据，Redis 可能更新失败或过期。", "ResQ Lua 比较完整 PROCESSING 所有者，避免旧请求清理新处理者。", "公开锁所有者比较可解释原则，但 PROCESSING 请求状态不等于时隙 Redisson 锁。"], ["redis_lock"]),
 ("mixed_004", "mixed", "colloquial", "对照 Redis 官方限流示例，ResQ 的每分钟十次为什么不等于任意连续六十秒都最多十次，也不是每天最多十次预约？",
  [1, 3, 46, 47], ["ResQ 按用户和自然分钟分桶，是固定窗口；跨桶边界可在连续六十秒内超过十次。", "默认十次是新预约尝试频率，已完成合法重试先返回。", "不能从该限流推导每日成功预约配额；公开 INCR/EXPIRE 仅解释计数模式。"], ["redis_incr"]),
 ("insufficient_001", "insufficient", "colloquial", "ResQ 每个普通用户每天最多能成功预约多少次？请给出具体业务配额。",
  [46, 47], ["明确本次证据不能给出每日成功预约次数配额，不编造数值。", "每自然分钟默认十次是请求限流，不能替代每日成功次数上限。", "说明需要每日配额配置或实现依据才能确认。"], []),
 ("insufficient_002", "insufficient", "technical", "ResQ VIP 用户候补优先权的具体加权公式和各等级权重是多少？",
  [39, 40, 42], ["明确缺少 VIP 优先权及权重公式依据，不编造等级或数值。", "当前证据只支持递增序号先到先排，不可把 ZSet 推断为已实现 VIP 权重。"], []),
 ("insufficient_003", "insufficient", "colloquial", "ResQ 一个时隙的候补队列最多允许多少人？满员时返回什么专用错误码？",
  [38, 39, 40, 42], ["明确候补最大人数及满员专用错误码在本次资料中没有依据。", "已有入队时隙状态、TTL、去重规则不等于人数配额，不编造容量与错误码。"], []),
 ("insufficient_004", "insufficient", "colloquial", "ResQ 一个用户最多能同时持有几个待确认预约？超出上限时采用什么处理规则？",
  [1, 20, 21, 26, 46], ["明确本次资料未给用户同时持有 PENDING 的数量上限及超限规则。", "同一时隙占用、requestId 幂等及分钟请求限流不能推出用户并行预约配额。"], []),
]


def build(output=DEFAULT_CASES):
    output = Path(output)
    if output.exists():
        raise FileExistsError("Dataset is already frozen; use a new version and record amendments")
    m = load_manifest()
    resq = Path("/home/colaminos/resq")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=resq, text=True).strip()
    if commit != m["source_commit"]:
        raise ValueError("Source revision changed")
    checks = {}
    for rel, ref in m["source_files"].items():
        actual = hashlib.sha256((resq / rel).read_bytes()).hexdigest()
        if actual != ref["sha256"]:
            raise ValueError("Source hash changed: " + rel)
        checks[rel] = actual
    rows = []
    for cid, category, style, question, indices, points, public in DEFINITIONS:
        refs = [{k: m["chunks"][i][k] for k in ("chunk_id", "source", "section")} for i in indices]
        row = {"case_id": cid, "dataset_version": "resq-eval-v1", "category": category,
               "query_style": style, "question": question, "corpus_hash": m["manifest_hash"],
               "expected_evidence": refs, "expected_points": points,
               "public_sources": [PUBLIC[p] for p in public],
               "expected_behavior": "qualified_abstention" if category == "insufficient" else "answer",
               "annotation": {"method": "Codex model-assisted direct corpus/source cross-check",
                              "human_verified": False, "source_commit": commit},
               "notes": "参考集合包括直接支持至少一个要点的完整或部分片段；不把标题/版本页视为相关。"
                        "同一事实的源码与解释都算可接受证据，主 Recall 仍按独立 Chunk 的并集计算，"
                        "不把语义重复自动折叠为一个 Chunk；答案要点覆盖另评。"}
        if category == "insufficient":
            row["missing_information"] = points[0]
            row["absence_audit"] = "核对全部八篇 Markdown、ReservationService/LockService/WaitlistService、"
            row["absence_audit"] += "请求状态/限流 Lua 与 Mapper/DDL，并搜索当前 Java/Lua 的 VIP/quota/配额/每日/人数上限；"
            row["absence_audit"] += "结论限定为已核对固定版本范围，不能仅凭一次检索判缺失。参考 Chunk 仅为背景，不纳入 E1 Recall。"
        rows.append(row)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    load_cases(output, m)
    write_json(output.with_suffix(".meta.json"), {"version": "resq-eval-v1", "cases_hash": digest(rows),
        "created_at": datetime.now(timezone.utc).isoformat(), "frozen_before_first_experiment": True,
        "counts": {"local": 12, "mixed": 4, "insufficient": 4},
        "local_styles": {"technical": 6, "colloquial": 6}, "source_hash_checks": checks,
        "public_reference_method": "Primary official pages checked with browsing; summaries are annotations, not Agent evidence",
        "human_review_pending": True, "amendments": []})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_CASES)
    args = parser.parse_args()
    print("Frozen cases:", len(build(args.output)))
