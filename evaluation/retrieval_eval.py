"""E1/E2/E7: same frozen chunks, raw questions, filters and metric definitions."""
import time
from dataclasses import asdict
from pathlib import Path

from evaluation.bm25_retriever import BM25Retriever
from evaluation.dataset import verify_collection
from evaluation.metrics import aggregate_retrieval, retrieval_metrics
from evaluation.performance import latency_stats
from evaluation.storage import digest, read_json, start_run, write_json


def evaluate_retrieval(manifest, cases, *, methods=("bm25", "vector"), ks=(3,), directory=None):
    from rag.settings import Settings
    settings = Settings.from_env()
    # Pin version and collection; fail rather than silently evaluate an altered model/config.
    if settings.model != manifest["embedding_profile"]["model"]:
        raise ValueError("Embedding model differs from frozen manifest")
    config = {"manifest_hash": manifest["manifest_hash"], "cases_hash": digest(cases),
              "case_ids": [c["case_id"] for c in cases], "methods": list(methods), "ks": list(ks),
              "settings": {k: getattr(settings, k) for k in
                           ("mode", "collection", "model", "score_threshold", "query_prefix", "top_k")},
              "query_rewrite": False, "filters": {"project": manifest["project"], "version": manifest["version"]},
              "rrf": {"constant": 60, "candidate_k": 10} if "rrf" in methods else None}
    path = start_run("retrieval", config, directory)
    write_json(path / "cases.snapshot.json", cases)
    write_json(path / "corpus.snapshot.json", manifest)
    bm25 = BM25Retriever(manifest["chunks"]) if {"bm25", "rrf"} & set(methods) else None
    retriever, preparation, vector_error = None, {}, None
    if bm25:
        preparation["bm25"] = {"build_seconds": bm25.build_seconds, "config": bm25.config}
    if {"vector", "rrf"} & set(methods):
        from rag.retriever import Retriever
        try:
            preparation["collection_audit"] = verify_collection(manifest, settings)
            retriever = Retriever(settings)
            # A generic, unscored warmup separates model startup from all measured questions.
            warm = retriever.retrieve("检索预热", top_k=1, filters=config["filters"])
            if warm["metrics"]["vector_name"] != manifest["vector_name"]:
                raise ValueError("Actual model fingerprint differs from frozen manifest")
            preparation["vector_warmup"] = warm
        except Exception as exc:
            vector_error = {"error": str(exc), "error_type": type(exc).__name__}
            preparation["vector_error"] = vector_error
    prep_path = path / ("preparation_" + str(time.time_ns()) + ".json")
    write_json(prep_path, preparation)
    records = []
    try:
        for method in methods:
            for k in ks:
                for case in cases:
                    record_path = path / f"{method}_k{k}_{case['case_id']}.json"
                    if record_path.exists():
                        records.append(read_json(record_path))
                        continue
                    row = {"case_id": case["case_id"], "question": case["question"],
                           "query_style": case["query_style"], "category": case["category"],
                           "method": method, "k": k, "experiment_type": "offline_retrieval_no_generative_API",
                           "manifest_hash": manifest["manifest_hash"]}
                    start = time.perf_counter()
                    try:
                        if method == "bm25":
                            hits = bm25.retrieve(case["question"], top_k=k)
                            timing = {"bm25_query_seconds": time.perf_counter() - start}
                        elif method == "vector":
                            if vector_error:
                                raise RuntimeError(vector_error["error"])
                            result = retriever.retrieve(case["question"], top_k=k, filters=config["filters"])
                            hits, timing = result["results"], result["metrics"]
                        else:
                            from evaluation.fusion import reciprocal_rank_fusion
                            if vector_error:
                                raise RuntimeError(vector_error["error"])
                            if k > 10:
                                raise ValueError("RRF candidate pool is fixed at 10 per retriever")
                            lexical_start = time.perf_counter()
                            lexical = bm25.retrieve(case["question"], top_k=10)
                            lexical_seconds = time.perf_counter() - lexical_start
                            dense = retriever.retrieve(case["question"], top_k=10, filters=config["filters"])
                            hits = reciprocal_rank_fusion([lexical, dense["results"]], top_k=k)
                            timing = {**dense["metrics"], "bm25_query_seconds": lexical_seconds,
                                      "rrf_candidate_k_per_method": 10}
                            row["component_results"] = {"bm25": lexical, "vector": dense["results"]}
                        ids = [h["chunk_id"] for h in hits]
                        if set(ids) - {c["chunk_id"] for c in manifest["chunks"]}:
                            raise ValueError("Retriever returned a non-frozen chunk")
                        row.update(status="ok", results=hits, timing=timing,
                                   elapsed_seconds=time.perf_counter() - start,
                                   metrics=retrieval_metrics(ids, [e["chunk_id"] for e in case["expected_evidence"]], k))
                    except Exception as exc:
                        row.update(status="failed", results=None, metrics=None,
                                   error_type=type(exc).__name__, error=str(exc),
                                   elapsed_seconds=time.perf_counter() - start)
                    write_json(record_path, row)
                    records.append(row)
    finally:
        if retriever:
            retriever.close()
    summary = {}
    for method in methods:
        for k in ks:
            subset = [r for r in records if r["method"] == method and r["k"] == k]
            value = aggregate_retrieval(subset)
            value["latency_seconds"] = latency_stats([r["elapsed_seconds"] for r in subset if r["status"] == "ok"])
            value["by_style"] = {s: aggregate_retrieval([r for r in subset if r["query_style"] == s])
                                 for s in ("technical", "colloquial")}
            summary[f"{method}@{k}"] = value
    write_json(path / "summary.json", summary)
    return path, summary
