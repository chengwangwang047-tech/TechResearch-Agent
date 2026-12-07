"""Frozen corpus and source-backed labels. These labels never enter the evaluated Agent."""
import hashlib
import json
import re
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from evaluation.storage import ROOT, digest, read_json, write_json

DEFAULT_MANIFEST = ROOT / "evaluation/cases/corpus_v1.json"
DEFAULT_CASES = ROOT / "evaluation/cases/resq_eval_v1.jsonl"


def load_manifest(path=DEFAULT_MANIFEST):
    data = read_json(path)
    identity = {k: v for k, v in data.items() if k != "manifest_hash"}
    if digest(identity) != data["manifest_hash"]:
        raise ValueError("Corpus manifest hash mismatch")
    chunks = data["chunks"]
    if not chunks or len({c["chunk_id"] for c in chunks}) != len(chunks):
        raise ValueError("Empty corpus or duplicate chunk IDs")
    for c in chunks:
        if hashlib.sha256(c["content"].encode()).hexdigest() != c["content_hash"]:
            raise ValueError("Chunk content hash mismatch")
    return data


def load_cases(path=DEFAULT_CASES, manifest=None, *, require_suite=True):
    manifest = manifest or load_manifest()
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]
    if len({r["case_id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate case ID")
    by_id = {c["chunk_id"]: c for c in manifest["chunks"]}
    for row in rows:
        if not re.fullmatch(r"[a-z]+_[0-9]{3}", row["case_id"]):
            raise ValueError("Invalid case ID")
        if row["category"] not in {"local", "mixed", "insufficient"}:
            raise ValueError("Unknown category")
        if row["query_style"] not in {"technical", "colloquial"}:
            raise ValueError("Unknown query style")
        if not isinstance(row["question"], str) or not row["question"].strip():
            raise ValueError("Empty question")
        if not row["expected_points"] or any(not isinstance(p, str) or not p.strip()
                                             for p in row["expected_points"]):
            raise ValueError("Missing answer points")
        evidence = row["expected_evidence"]
        if len({e["chunk_id"] for e in evidence}) != len(evidence):
            raise ValueError("Duplicate reference chunk")
        for ref in evidence:
            chunk = by_id.get(ref["chunk_id"])
            if chunk is None or any(ref[k] != chunk[k] for k in ("source", "section")):
                raise ValueError("Reference evidence does not match frozen corpus")
        if row["category"] == "local" and not evidence:
            raise ValueError("Local cases require reference chunks")
        if row["category"] == "mixed" and not row.get("public_sources"):
            raise ValueError("Mixed cases require public reference sources")
        if row["category"] == "insufficient" and (
            row["expected_behavior"] != "qualified_abstention" or not row.get("missing_information")
        ):
            raise ValueError("Insufficient cases must identify the missing rule")
        if row["corpus_hash"] != manifest["manifest_hash"]:
            raise ValueError("Case corpus version mismatch")
    metadata = Path(path).with_suffix(".meta.json")
    if metadata.exists() and read_json(metadata)["cases_hash"] != digest(rows):
        raise ValueError("Frozen labels changed; create a new version and record amendments")
    if require_suite and Counter(r["category"] for r in rows) != {
        "local": 12, "mixed": 4, "insufficient": 4
    }:
        raise ValueError("Expected exactly 12 local / 4 mixed / 4 insufficient cases")
    return rows


def select_cases(cases, ids=None, category=None):
    if ids and set(ids) - {r["case_id"] for r in cases}:
        raise ValueError("Unknown case ID")
    return [r for r in cases if (not ids or r["case_id"] in ids)
            and (not category or r["category"] == category)]


def verify_collection(manifest, settings, *, store=None):
    """Read every page; reject stale points, missing points or any altered payload."""
    from rag.vector_store import VectorStore
    owned = store is None
    store = store or VectorStore(settings, manifest["dimension"], manifest["vector_name"])
    try:
        info = store.ensure_collection()
        points, offset = [], None
        while True:
            page, offset = store.client.scroll(settings.collection, limit=64, offset=offset,
                                               with_payload=True, with_vectors=False)
            points.extend(page)
            if offset is None:
                break
        expected = {c["point_id"]: {k: v for k, v in c.items() if k != "point_id"}
                    for c in manifest["chunks"]}
        actual = {str(p.id): p.payload for p in points}
        if actual != expected:
            raise ValueError("Collection differs from frozen chunks; use an isolated evaluation collection")
        return {"status": "verified", "points": len(points), "payloads_equal": True,
                "collection_config": info.config.model_dump(mode="json")}
    finally:
        if owned:
            store.close()


def freeze_corpus(output=DEFAULT_MANIFEST):
    from rag.chunker import chunk_document
    from rag.embedding import Embedder
    from rag.loader import load_markdown
    from rag.settings import Settings
    if Path(output).exists():
        raise FileExistsError("Frozen manifest already exists; choose a new version")
    settings = Settings.from_env()
    source = read_json(ROOT / "knowledge/manifest.json")
    documents = load_markdown(ROOT / "knowledge/resq", project=source["project"],
                              version=source["version"])
    document_hashes = {d.source: hashlib.sha256((ROOT / "knowledge/resq" / d.source).read_bytes()).hexdigest()
                       for d in documents}
    if document_hashes != source["documents"]:
        raise ValueError("Day 5 document version changed")
    start = time.perf_counter()
    embedder = Embedder(settings)
    cold = time.perf_counter() - start
    chunks = [c for d in documents for c in chunk_document(d, embedder.tokenizer,
              max_tokens=settings.chunk_tokens, overlap=settings.overlap_tokens)]
    manifest = {"schema_version": 1, "project": source["project"], "version": source["version"],
                "source_commit": source["source_commit"], "source_files": source["source_files"],
                "documents": document_hashes, "document_count": len(documents),
                "chunk_count": len(chunks), "chunks": [c.payload() | {"point_id": c.point_id} for c in chunks],
                "embedding_profile": embedder.profile, "vector_name": embedder.vector_name,
                "dimension": embedder.dimension, "distance": "Cosine",
                "chunk_settings": {"max_tokens": settings.chunk_tokens, "overlap": settings.overlap_tokens},
                "retrieval_settings": {k: getattr(settings, k) for k in
                    ("model", "mode", "collection", "top_k", "score_threshold", "query_prefix")}}
    manifest["manifest_hash"] = digest(manifest)
    write_json(output, manifest)
    audit = {"cold_model_load_seconds_including_probe_and_fingerprint": cold}
    try:
        audit["qdrant"] = verify_collection(manifest, settings)
    except Exception as exc:
        audit["qdrant"] = {"status": "failed", "error_type": type(exc).__name__, "error": str(exc)}
    write_json(Path(output).with_suffix(".audit.json"), audit)
    return manifest
