"""Binary relevance at physical rank positions; duplicate IDs never earn extra credit."""
import math
from statistics import mean

METRICS = ("hit_rate", "recall", "precision", "mrr", "ndcg")


def retrieval_metrics(ranked_ids, relevant_ids, k=3):
    if type(k) is not int or k < 1:
        raise ValueError("K must be a positive integer")
    relevant = set(relevant_ids)
    if not relevant:
        return {"status": "no_ground_truth", "k": k, "returned": min(len(ranked_ids), k),
                "hits": None, "relevant": 0, **{m: None for m in METRICS}}
    seen, ranks = set(), []
    for rank, chunk_id in enumerate(ranked_ids[:k], 1):
        if chunk_id in relevant and chunk_id not in seen:
            ranks.append(rank)
        seen.add(chunk_id)
    hits = len(ranks)
    dcg = sum(1 / math.log2(r + 1) for r in ranks)
    ideal = sum(1 / math.log2(r + 1) for r in range(1, min(k, len(relevant)) + 1))
    return {"status": "ok", "k": k, "returned": min(len(ranked_ids), k),
            "hits": hits, "relevant": len(relevant), "hit_rate": int(hits > 0),
            "recall": hits / len(relevant), "precision": hits / k,
            "mrr": 1 / ranks[0] if ranks else 0.0, "ndcg": dcg / ideal}


def aggregate_retrieval(records):
    valid = [r for r in records if r["status"] == "ok" and r["metrics"]["status"] == "ok"]
    failed = sum(r["status"] == "failed" for r in records)
    n = len(records)
    scored_planned = len(valid) + failed
    return {"planned": n, "evaluated": len(valid), "failed": failed,
            "no_ground_truth": sum(r["status"] == "ok" and r["metrics"]["status"] == "no_ground_truth"
                                   for r in records),
            "coverage": len(valid) / n if n else None,
            "macro": {m: mean(r["metrics"][m] for r in valid) if valid else None for m in METRICS},
            "hit_fraction": [sum(r["metrics"]["hits"] > 0 for r in valid), len(valid)],
            "per_case_basis": [{"case_id": r["case_id"], **r["metrics"]} for r in valid],
            "failure_penalized_macro": {
                m: sum(r["metrics"][m] for r in valid) / scored_planned if scored_planned else None for m in METRICS}}
