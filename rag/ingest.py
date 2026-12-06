import argparse
import json
import time
from dataclasses import asdict
from pathlib import Path

from rag.chunker import chunk_document
from rag.embedding import Embedder
from rag.errors import RagError
from rag.loader import load_markdown
from rag.settings import ROOT, Settings
from rag.vector_store import VectorStore


def ingest(root, *, project, version, settings=None):
    settings = settings or Settings.from_env()
    started = time.monotonic()
    documents = load_markdown(Path(root), project=project, version=version)
    if not documents:
        raise RagError("knowledge_empty", "指定目录没有有效 Markdown")
    embedder = Embedder(settings)
    chunks = [c for d in documents for c in chunk_document(
        d, embedder.tokenizer, max_tokens=settings.chunk_tokens, overlap=settings.overlap_tokens)]
    if not chunks:
        raise RagError("knowledge_empty", "没有有效片段")
    store = VectorStore(settings, embedder.dimension, embedder.vector_name)
    try:
        store.ensure_collection(create=True)
        for start in range(0, len(chunks), 16):
            batch = chunks[start:start + 16]
            store.upsert(batch, embedder.documents([c.content for c in batch]))
        count = store.client.count(settings.collection, exact=True).count
        return {"documents": len(documents), "chunks": len(chunks), "collection_points": count,
                "project": project, "version": version, "settings": asdict(settings),
                "profile": embedder.profile, "vector_name": embedder.vector_name,
                "embedding_calls": embedder.calls, "embedding_seconds": embedder.seconds,
                "elapsed_seconds": time.monotonic() - started,
                "chunk_manifest": [c.payload() | {"point_id": c.point_id} for c in chunks]}
    finally:
        store.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT / "knowledge/resq")
    parser.add_argument("--project", default="ResQ")
    parser.add_argument("--version", default="resq-4384437-day5-v1")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = ingest(args.root, project=args.project, version=args.version)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "chunk_manifest"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
