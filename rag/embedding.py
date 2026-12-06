import hashlib
import json
import time
from importlib.metadata import version

import numpy as np
from fastembed import TextEmbedding
from tokenizers import Tokenizer

from rag.errors import RagError
from rag.settings import Settings


class Embedder:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.calls = 0
        self.seconds = 0.0
        try:
            self.model = TextEmbedding(model_name=settings.model, cache_dir=settings.cache_dir,
                                       threads=2, providers=["CPUExecutionProvider"])
            # A separate, untruncated tokenizer is required for measuring/splitting long input.
            model_dir = self.model.model._model_dir
            truncation = self.model.model.tokenizer.truncation
            actual_max = truncation["max_length"] if truncation else settings.max_tokens
            if settings.max_tokens > actual_max or settings.chunk_tokens + 2 > settings.max_tokens:
                raise RagError("model_limit_mismatch", "Token 上限与实际 Tokenizer/切块配置不兼容")
            self.actual_max_tokens = actual_max
            self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
            self.dimension = len(self.documents(["向量维度探测"])[0])
            profile = {"model": settings.model, "fastembed": version("fastembed"),
                       "max_tokens": settings.max_tokens, "query_prefix": settings.query_prefix,
                       "preprocessing": "strip-v1", "dimension": self.dimension,
                       "artifacts": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in sorted(model_dir.rglob("*"))
                                     if p.is_file() and p.suffix in {".onnx", ".json", ".txt"}}}
            self.profile = profile
            self.vector_name = "embedding_" + hashlib.sha256(
                json.dumps(profile, sort_keys=True).encode()).hexdigest()[:24]
        except RagError:
            raise
        except Exception as exc:
            raise RagError("embedding_load_failed", "Embedding 模型加载失败：" + type(exc).__name__) from exc

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts or any(not isinstance(t, str) or not t.strip() for t in texts):
            raise RagError("invalid_input", "Embedding 输入不能为空")
        texts = [text.strip() for text in texts]
        if hasattr(self, "tokenizer") and any(
            len(self.tokenizer.encode(t).ids) > self.settings.max_tokens for t in texts
        ):
            raise RagError("input_too_long", "Embedding 输入超过模型 Token 上限，拒绝静默截断")
        started = time.monotonic()
        self.calls += 1
        try:
            vectors = [np.asarray(v, dtype=np.float32) for v in self.model.embed(texts, batch_size=16)]
            if len(vectors) != len(texts):
                raise ValueError("Missing embedding vectors")
            expected = getattr(self, "dimension", vectors[0].size)
            for vector in vectors:
                if vector.ndim != 1 or vector.size != expected or not np.isfinite(vector).all():
                    raise ValueError("Invalid embedding dimension or values")
                norm = np.linalg.norm(vector)
                if norm == 0:
                    raise ValueError("Zero embedding")
            return [(v / np.linalg.norm(v)).tolist() for v in vectors]
        except Exception as exc:
            raise RagError("embedding_failed", "Embedding 推理失败：" + type(exc).__name__) from exc
        finally:
            self.seconds += time.monotonic() - started

    def documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)

    def query(self, text: str) -> list[float]:
        if not isinstance(text, str) or not text.strip():
            raise RagError("invalid_query", "查询不能为空")
        return self._embed([self.settings.query_prefix + text.strip()])[0]
