"""Observed API usage and latency. Missing usage and unknown prices are never zero."""
import math
from statistics import mean, median


def latency_stats(values):
    values = sorted(values)
    if not values:
        return {"n": 0, "mean": None, "median": None, "max": None, "p95": None, "p99": None}
    def percentile(q):
        position = (len(values) - 1) * q
        a, b = math.floor(position), math.ceil(position)
        return values[a] + (values[b] - values[a]) * (position - a)
    return {"n": len(values), "mean": mean(values), "median": median(values), "max": max(values),
            "p95": percentile(.95), "p99": percentile(.99),
            "percentile_note": "empirical interpolation; small samples do not characterize production tails"}


def usage_summary(attempts):
    fields = ("prompt_tokens", "completion_tokens", "total_tokens",
              "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")
    counts = {}
    for field in fields:
        known = [a["usage"][field] for a in attempts if isinstance(a.get("usage"), dict)
                 and type(a["usage"].get(field)) is int]
        counts[field] = {"known_sum": sum(known) if known else None,
                         "known_requests": len(known), "unknown_requests": len(attempts) - len(known)}
    return {"attempts": len(attempts), "fields": counts, "actual_cost": None,
            "cost_note": "No verified billing tariff for the configured endpoint; unreported attempts may be billed"}
