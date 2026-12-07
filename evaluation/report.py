"""Recompute summaries from preserved records; never infer task success from program status."""
import json
from collections import Counter
from pathlib import Path

from evaluation.performance import latency_stats, usage_summary
from evaluation.storage import digest, read_json, start_run, write_json


def _case_records(directory, ids):
    if not directory:
        return []
    return [read_json(Path(directory) / (cid + ".json")) for cid in ids
            if (Path(directory) / (cid + ".json")).exists()]


def summarize(cases, *, retrieval_run=None, agent_run=None, judge_run=None, directory=None, case_ids=None):
    """Filter Agent/Judge rows by case IDs; retain the saved retrieval run's explicit cohort."""
    if judge_run and agent_run:
        actual_source = read_json(Path(judge_run) / "run.json")["config"]["agent_run"]
        if Path(actual_source).resolve() != Path(agent_run).resolve():
            raise ValueError("Judge records belong to a different Agent run")
    ids = [c["case_id"] for c in cases if not case_ids or c["case_id"] in case_ids]
    config = {"suite_hash": digest(cases), "retrieval_run": str(retrieval_run) if retrieval_run else None,
              "agent_run": str(agent_run) if agent_run else None,
              "judge_run": str(judge_run) if judge_run else None, "case_ids": case_ids}
    path = start_run("summary", config, directory)
    result = {"suite_size": len(cases), "retrieval": read_json(Path(retrieval_run) / "summary.json") if retrieval_run else None}
    agents = _case_records(agent_run, ids)
    judges = _case_records(judge_run, ids)
    planned = read_json(Path(agent_run) / "run.json")["config"]["case_ids"] if agent_run else []
    planned = [cid for cid in planned if cid in ids]
    api_attempts = []
    if agent_run and (Path(agent_run) / "events.jsonl").exists():
        api_attempts = [json.loads(line) for line in (Path(agent_run) / "events.jsonl").read_text().splitlines()
                        if json.loads(line)["kind"] == "model" and json.loads(line)["case_id"] in ids]
    good_reviews = [j for j in judges if j["status"] == "ok"]
    tool_n = sum(a["trace"]["tool_dispatch_success"][1] for a in agents)
    tool_good = sum(a["trace"]["tool_dispatch_success"][0] for a in agents)
    eligible_cache = sum(a["trace"]["cache_requests"] for a in agents)
    result["agent"] = {"planned": len(planned), "executed": len(agents),
        "pending_case_ids": sorted(set(planned) - {a["case_id"] for a in agents}),
        "suite_coverage": [len(agents), len(cases)],
        "execution_success": [sum(a["execution_success"] for a in agents), len(agents)],
        "report_completed": [sum(a["report_completed"] for a in agents), len(agents)],
        "task_pass_judge_known": [sum(j["judgment"]["overall"] == "PASS" for j in good_reviews), len(good_reviews)],
        "review_coverage": [len(good_reviews), len(agents)],
        "task_unknown": len(agents) - len(good_reviews),
        "status_distribution": dict(Counter(a["status"] for a in agents)),
        "latency_seconds": latency_stats([a["elapsed_seconds"] for a in agents]),
        "api_usage": usage_summary(api_attempts),
        "tool_dispatch_success": [tool_good, tool_n],
        "tool_calls_by_name": dict(sum((Counter(a["trace"]["tool_attempts_by_name"]) for a in agents), Counter())),
        "cache_hit_fraction": [sum(a["trace"]["cache_hits"] for a in agents), eligible_cache],
        "model_retries": sum(a["trace"]["model_retries"] for a in agents),
        "tool_retries": sum(a["trace"]["tool_retries"] for a in agents),
        "per_case": [{"case_id": a["case_id"], "status": a["status"], "elapsed_seconds": a["elapsed_seconds"],
                      "model_attempts": a["trace"]["model_attempts"], "trace": a["trace"]} for a in agents]}
    reviewed_claims = sum(j["quality"]["reviewed_claims"] for j in good_reviews)
    result["judge"] = {"reviewed_reports": len(good_reviews), "failed_reports": len(judges) - len(good_reviews),
        "reviewed_claims": reviewed_claims,
        "unknown_claims": sum(j["quality"]["unknown_claims"] for j in good_reviews),
        "unreviewed_important_claim_count": None,
        "judgment_distribution": dict(Counter(j["judgment"]["overall"] for j in good_reviews)),
        "elapsed_seconds": latency_stats([j["elapsed_seconds"] for j in judges]),
        "api_usage": usage_summary([a for j in judges for a in j["attempts"]]),
        "human_verified": False,
        "per_case": [{"case_id": j["case_id"], "status": j["status"], "quality": j["quality"],
                      "citation_validity": j["citation_validity"],
                      "overall": j["judgment"]["overall"] if j["judgment"] else "UNKNOWN"} for j in judges]}
    write_json(path / "summary.json", result)
    lines = ["# Day 6 自动汇总", "", "数值来自真实记录；生成质量是模型辅助抽样评审，尚无人类核验。", "",
             f"固定题集 {len(cases)} 题；Agent 实际运行 {len(agents)} 题。", "",
             "|检索方案|有效/计划|Hit Rate|Recall|Precision|MRR|NDCG|", "|---|---:|---:|---:|---:|---:|---:|"]
    for name, row in (result["retrieval"] or {}).items():
        m = row["macro"]
        def percent(value): return "UNKNOWN" if value is None else f"{value:.4f}"
        lines.append(f"|{name}|{row['evaluated']}/{row['planned']}|" + "|".join(percent(m[k]) for k in
                     ("hit_rate", "recall", "precision", "mrr", "ndcg")) + "|")
    lines.extend(["", "|用例|程序状态|耗时/秒|模型请求尝试|", "|---|---|---:|---:|"])
    for a in agents:
        lines.append(f"|{a['case_id']}|{a['status']}|{a['elapsed_seconds']:.3f}|{a['trace']['model_attempts']}|")
    lines.extend(["", "完整分子/分母、失败数、用量缺失和阶段耗时见同目录 summary.json。",
                  "价格与搜索计费规则未获核实，实际费用 UNKNOWN；不把缺失 usage 计为零。"])
    (path / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
