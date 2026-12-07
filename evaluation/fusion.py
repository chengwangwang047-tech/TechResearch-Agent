"""Generic RRF experiment; original Agent and E1 retrievers remain independently usable."""


def reciprocal_rank_fusion(rankings, *, top_k=3, constant=60):
    if type(top_k) is not int or top_k < 1 or constant <= 0:
        raise ValueError("Invalid RRF parameters")
    scores, originals = {}, {}
    for ranking in rankings:
        seen = set()
        for rank, hit in enumerate(ranking, 1):
            cid = hit["chunk_id"]
            if cid in seen:
                continue
            seen.add(cid)
            scores[cid] = scores.get(cid, 0.) + 1 / (constant + rank)
            originals.setdefault(cid, hit)
    ordered = sorted(scores, key=lambda cid: (-scores[cid], cid))[:top_k]
    return [{**originals[cid], "rank": rank, "score": scores[cid], "score_type": "rrf"}
            for rank, cid in enumerate(ordered, 1)]
