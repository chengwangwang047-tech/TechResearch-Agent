import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    model: str = "BAAI/bge-small-zh-v1.5"
    cache_dir: str = str(ROOT / ".cache/fastembed")
    collection: str = "techresearch_day5_v1"
    mode: str = "server"
    url: str = "http://127.0.0.1:6333"
    local_path: str = str(ROOT / ".data/qdrant")
    top_k: int = 3
    score_threshold: float | None = None
    request_timeout: float = 10.0
    tool_timeout: float = 30.0
    max_tokens: int = 512
    chunk_tokens: int = 400
    overlap_tokens: int = 48
    query_prefix: str = "为这个句子生成表示以用于检索相关文章："

    @classmethod
    def from_env(cls):
        runtime = ROOT / "rag-runtime.json"
        selected = json.loads(runtime.read_text(encoding="utf-8")) if runtime.exists() else {}
        threshold = os.getenv("RAG_SCORE_THRESHOLD")
        value = cls(
            model=os.getenv("RAG_MODEL", cls.model),
            cache_dir=os.getenv("RAG_CACHE_DIR", cls.cache_dir),
            collection=os.getenv("QDRANT_COLLECTION", cls.collection),
            mode=os.getenv("RAG_MODE", selected.get("mode", cls.mode)),
            url=os.getenv("QDRANT_URL", cls.url),
            local_path=os.getenv("QDRANT_PATH", cls.local_path),
            top_k=int(os.getenv("RAG_TOP_K", "3")),
            score_threshold=float(threshold) if threshold else None,
        )
        if value.mode not in {"server", "local"} or not 1 <= value.top_k <= 20:
            raise ValueError("Invalid RAG mode or Top-K")
        if value.score_threshold is not None and not -1 <= value.score_threshold <= 1:
            raise ValueError("Cosine threshold must be within [-1, 1]")
        return value
