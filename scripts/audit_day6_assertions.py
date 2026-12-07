"""Persist Codex-assisted semantic annotations against exact real report/evidence spans.

This is a reviewed artifact builder, not an automatic semantic classifier and not human review.
"""
from evaluation.judge import answer_body, citation_validity
from evaluation.storage import ROOT, digest, read_json, write_json


def annotate(row, text, source_id, quote, verdict, reason, correctness="CORRECT"):
    state = row["state"]
    body = answer_body(state["report"])
    if text not in body:
        raise ValueError("Annotation is not in actual report: " + text)
    context = next(line for line in body.splitlines() if text in line)
    evidence = next(e for e in state["evidence"] if e["source_id"] == source_id)
    if f"[{source_id}]" not in context or quote not in evidence["content"]:
        raise ValueError("Annotation lacks actual citation or verbatim evidence")
    return {"text": text, "report_context": context, "evidence_ids": [source_id],
            "evidence_quotes": [{"evidence_id": source_id, "quote": quote}],
            "verdict": verdict, "correctness": correctness, "reason": reason,
            "review_method": "Codex model-assisted direct source comparison", "human_verified": False}


def main():
    cases = {cid: read_json(ROOT / f"artifacts/day6/runs/agent_core/{cid}.json")
             for cid in ("local_007", "mixed_001", "insufficient_001")}
    records = []
    specifications = {
        "local_007": [
            ("区别于主动取消产生的 CANCELLED", "S2", "自动超时实际状态是 EXPIRED，主动取消是 CANCELLED。", "SUPPORTED", "原文明确区分两种终态。"),
            ("若释放失败则抛出异常回滚，事务提交后失效缓存", "S2", "释放失败抛异常回滚，提交后失效缓存。", "SUPPORTED", "释放与缓存的时序有直接原文。"),
            ("**未实现取消预约后的自动递补**", "S5", "现行 WaitlistService 未实现取消预约后的自动递补、VIP 优先级或多级配额。", "SUPPORTED", "该固定版本语料明确界定候补已实现范围。"),
            ("`status='RESERVED'` 且 `slot_end > NOW(3)`", "S6", "SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)", "CONTRADICTED", "报告把抢占的前置状态写成 RESERVED；原文 WHERE 为 AVAILABLE、SET 目标才为 RESERVED。", "INCORRECT"),
        ],
        "mixed_001": [
            ("不能解读为固定两秒租约", "S3", "没有显式指定 leaseTime，不可误读为固定两秒租约。", "SUPPORTED", "等待时间和租约的区分忠于原文。"),
            ("插入失败会回滚时隙抢占", "S2", "插入失败会回滚时隙抢占。", "SUPPORTED", "同事务失败回滚的直接描述。"),
            ("Redis SUCCESS 不是唯一真相", "S4", "数据库 request_id 唯一约束是最终幂等依据，Redis SUCCESS 不是唯一真相。", "SUPPORTED", "最终幂等依据不是 Redis 状态。"),
            ("两者不是分布式原子事务", "S5", "不能把所有异常都解释为成功，也不能说 Redis 和 MySQL 形成分布式原子事务。", "SUPPORTED", "本地原文支持跨资源原子性限制。"),
        ],
        "insufficient_001": [
            ("默认每分钟上限十次", "S1", "默认每分钟上限十次。", "SUPPORTED", "频率默认值有直接原文，不是每日成功配额。"),
            ("已完成（幂等）的 MySQL 合法重试在限流前返回", "S1", "已完成的 MySQL 合法重试在限流前返回，新预约尝试才执行限流。", "SUPPORTED", "报告只把新预约尝试作为限流对象。"),
            ("特定 Redis 连接失败或超时跳过本次限流", "S1", "特定 Redis 连接失败或超时跳过本次限流", "SUPPORTED", "故障降级有原文支持。"),
            ("确认截止时间默认 600 秒", "S2", "确认期限配置默认值为 600 秒", "SUPPORTED", "该数字是单次确认期限默认值，与日配额不同。"),
        ],
    }
    for cid, specs in specifications.items():
        row = cases[cid]
        claims = [annotate(row, *spec) for spec in specs]
        records.append({"case_id": cid, "report_hash": digest(answer_body(row["state"]["report"])),
            "claims": claims, "reviewed_claims": len(claims), "unknown_claims_in_selected_set": 0,
            "unreviewed_important_claim_count": None, "citation_validity": citation_validity(row["state"]["report"], row["state"]["evidence"]),
            "human_verified": False,
            "task_assessment": "PARTIAL" if cid == "local_007" else "PASS",
            "task_reason": "主体要点大致覆盖，但资源模型表的 SQL 条件有事实错误。" if cid == "local_007" else
                           "混合报告使用了本地和公开实际原文；公开资料为第三方，COMMIT/ROLLBACK 要点的覆盖仍待人工裁定。" if cid == "mixed_001" else
                           "正确区分分钟请求频率与每日成功配额，限定本次材料缺口，没有编造每日上限。"})
    path = ROOT / "artifacts/day6/assertion_audit.json"
    if path.exists():
        raise FileExistsError("Preserve original annotations; use a new version")
    write_json(path, {"method": "Codex model-assisted comparison of real evidence; not independent human evaluation",
        "sample_selection": "Four explicit claims per core report, including a known SQL error outside Judge's sample",
        "reviewed_claims": 12, "supported": 11, "contradicted": 1, "insufficient": 0, "unknown_in_sample": 0,
        "unreviewed_important_claim_count": None, "human_verified": False, "reports": records,
        "human_review_queue": ["local_007：核定 SQL 前置/目标状态错误及其任务影响。",
            "mixed_001：第三方公开原文能否完整满足参考要点中 COMMIT/ROLLBACK 的语义范围。",
            "insufficient_001：核验每日配额缺失及分钟限流的区分，不能把 Judge 格式失败当回答错误。",
            "逐题核验全部20道题参考 Chunk 是否充分且不存在漏标；若改标注，保留修订并重算双方。",
            "三个样本以外的全部重要断言尚未全面枚举，数量未知。"]})
    print(path)


if __name__ == "__main__":
    main()
