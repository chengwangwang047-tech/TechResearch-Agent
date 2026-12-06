import math

import httpx
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from rag.errors import RagError
from rag.settings import Settings


class VectorStore:
    def __init__(self, settings: Settings, dimension: int, vector_name: str, *, client=None):
        self.settings, self.dimension, self.vector_name = settings, dimension, vector_name
        self.client = client or (QdrantClient(path=settings.local_path) if settings.mode == "local"
                                 else QdrantClient(url=settings.url, timeout=settings.request_timeout))

    def _run(self, action):
        try:
            return action()
        except RagError:
            raise
        except Exception as exc:
            cause = exc.source if isinstance(exc, ResponseHandlingException) else exc
            if isinstance(cause, (httpx.TimeoutException, TimeoutError)):
                raise RagError("qdrant_timeout", "Qdrant 请求超时") from exc
            if isinstance(cause, (httpx.ConnectError, ConnectionError)):
                raise RagError("qdrant_unavailable", "Qdrant 无法连接") from exc
            if isinstance(exc, UnexpectedResponse) and exc.status_code == 404:
                raise RagError("collection_missing", "知识库 Collection 尚未构建") from exc
            raise RagError("qdrant_error", "Qdrant 操作失败：" + type(exc).__name__) from exc

    def ensure_collection(self, *, create=False):
        def action():
            exists = self.client.collection_exists(self.settings.collection)
            if not exists:
                if not create:
                    raise RagError("collection_missing", "知识库 Collection 尚未构建")
                self.client.create_collection(
                    self.settings.collection,
                    vectors_config={self.vector_name: models.VectorParams(
                        size=self.dimension, distance=models.Distance.COSINE)})
            info = self.client.get_collection(self.settings.collection)
            vectors = info.config.params.vectors
            if not isinstance(vectors, dict) or set(vectors) != {self.vector_name}:
                raise RagError("collection_incompatible", "Collection 模型指纹不兼容，请使用新的 Collection 名称")
            vector = vectors[self.vector_name]
            if vector.size != self.dimension or vector.distance != models.Distance.COSINE:
                raise RagError("collection_incompatible", "Collection 维度或距离配置不兼容")
            return info
        return self._run(action)

    def _validate_vector(self, vector):
        if len(vector) != self.dimension or not all(math.isfinite(float(v)) for v in vector):
            raise RagError("dimension_mismatch", "向量维度或数值非法")
        if not any(float(v) != 0 for v in vector):
            raise RagError("dimension_mismatch", "不允许零向量")

    def upsert(self, chunks, vectors):
        if len(chunks) != len(vectors):
            raise RagError("dimension_mismatch", "Chunk 与向量数量不匹配")
        points = []
        for chunk, vector in zip(chunks, vectors):
            self._validate_vector(vector)
            points.append(models.PointStruct(id=chunk.point_id, vector={self.vector_name: vector},
                                             payload=chunk.payload()))
        if points:
            self._run(lambda: self.client.upsert(self.settings.collection, points=points, wait=True))

    def query(self, vector, *, top_k=None, filters=None, threshold=None):
        self._validate_vector(vector)
        top_k = self.settings.top_k if top_k is None else top_k
        threshold = self.settings.score_threshold if threshold is None else threshold
        if type(top_k) is not int or not 1 <= top_k <= 20:
            raise RagError("invalid_query", "Top-K 必须为 1 到 20 的整数")
        if threshold is not None and (not math.isfinite(threshold) or not -1 <= threshold <= 1):
            raise RagError("invalid_query", "Cosine 阈值必须在 [-1, 1]")
        filters = filters or {}
        if set(filters) - {"project", "version", "source"} or any(
            not isinstance(v, str) or not v.strip() or len(v) > 200 for v in filters.values()
        ):
            raise RagError("invalid_query", "Metadata Filter 非法")
        self.ensure_collection()
        count = self._run(lambda: self.client.count(self.settings.collection, exact=True).count)
        if count == 0:
            raise RagError("knowledge_empty", "知识库没有 Point")
        query_filter = models.Filter(must=[models.FieldCondition(key=k, match=models.MatchValue(value=v))
                                          for k, v in filters.items()]) if filters else None
        response = self._run(lambda: self.client.query_points(
            self.settings.collection, query=vector, using=self.vector_name, query_filter=query_filter,
            limit=top_k, score_threshold=threshold, with_payload=True, with_vectors=False))
        result = []
        for rank, point in enumerate(response.points, 1):
            payload = point.payload or {}
            required = {"chunk_id", "project", "version", "source", "section", "content"}
            if not required <= payload.keys() or any(not isinstance(payload[k], str) or not payload[k].strip()
                                                     for k in required):
                raise RagError("invalid_payload", "知识库 Point 缺少可追溯的原文或 Metadata")
            result.append({**payload, "rank": rank, "score": point.score, "point_id": str(point.id)})
        return result

    def close(self):
        self.client.close()
