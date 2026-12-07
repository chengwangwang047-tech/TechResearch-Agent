"""Synchronous API with one reusable, killable CPU/database worker per process."""
import atexit
import asyncio
import json
import multiprocessing as mp
import threading
import time

from rag.errors import RagError
from rag.settings import Settings


def _worker(connection, settings):
    from rag.embedding import Embedder
    from rag.vector_store import VectorStore
    embedder = store = None
    try:
        while True:
            request = connection.recv()
            started = time.monotonic()
            try:
                cold = embedder is None
                calls = embedder.calls if embedder is not None else 0
                seconds = embedder.seconds if embedder is not None else 0.0
                load_started = time.perf_counter()
                if cold:
                    embedder = Embedder(settings)
                model_load_seconds = time.perf_counter() - load_started if cold else 0.0
                if store is None:
                    store = VectorStore(settings, embedder.dimension, embedder.vector_name)
                query_started = time.perf_counter()
                vector = embedder.query(request["query"])
                embedding_query_seconds = time.perf_counter() - query_started
                qdrant_started = time.perf_counter()
                hits = store.query(vector, top_k=request["top_k"], filters=request["filters"])
                qdrant_seconds = time.perf_counter() - qdrant_started
                connection.send({"results": hits, "metrics": {
                    "embedding_calls": embedder.calls - calls,
                    "embedding_probe_calls": int(cold),
                    "embedding_query_calls": 1,
                    "embedding_seconds": embedder.seconds - seconds,
                    "model_load_seconds_including_probe_and_fingerprint": model_load_seconds,
                    "embedding_query_seconds": embedding_query_seconds,
                    "qdrant_query_seconds_including_preflight": qdrant_seconds,
                    "worker_seconds": time.monotonic() - started,
                    "model": settings.model, "vector_name": embedder.vector_name,
                    "mode": settings.mode, "collection": settings.collection,
                    "top_k": request["top_k"], "threshold": settings.score_threshold}})
            except RagError as exc:
                connection.send({"error": str(exc), "error_code": exc.code})
            except Exception as exc:
                connection.send({"error": "RAG 内部失败：" + type(exc).__name__, "error_code": "retrieval_failed"})
    except (EOFError, BrokenPipeError):
        pass
    finally:
        if store is not None:
            store.close()
        connection.close()


class Retriever:
    def __init__(self, settings=None, *, worker_target=_worker):
        self.settings = settings or Settings.from_env()
        self._target = worker_target
        self._process = self._connection = None
        self._lock = threading.Lock()

    def _stop(self):
        if self._process is not None:
            if self._process.pid is not None:
                if self._process.is_alive():
                    self._process.terminate()
                self._process.join(timeout=0.2)
                if self._process.is_alive():
                    self._process.kill()
                    self._process.join(timeout=0.2)
                self._process.close()
            self._process = None
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def close(self):
        with self._lock:
            self._stop()

    def retrieve(self, query, *, filters=None, top_k=None, deadline=None):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("请通过 await asyncio.to_thread(retriever.retrieve, ...) 调用同步检索")
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
            raise RagError("invalid_query", "query 必须为 1 到 500 字符的字符串")
        filters = filters or {}
        if not isinstance(filters, dict) or set(filters) - {"project", "version", "source"} or any(
            not isinstance(v, str) or not 1 <= len(v.strip()) <= 200 for v in filters.values()
        ):
            raise RagError("invalid_query", "Metadata Filter 非法")
        top_k = self.settings.top_k if top_k is None else top_k
        if type(top_k) is not int or not 1 <= top_k <= 20:
            raise RagError("invalid_query", "Top-K 非法")
        started = time.monotonic()
        end = min(started + self.settings.tool_timeout, deadline) if deadline is not None else started + self.settings.tool_timeout
        if not self._lock.acquire(timeout=max(0, end - time.monotonic())):
            raise RagError("retrieval_timeout", "本地检索排队超时")
        try:
            if end <= time.monotonic():
                raise RagError("retrieval_timeout", "本地检索超过任务期限")
            if self._process is None or not self._process.is_alive():
                self._stop()
                context = mp.get_context("spawn")
                parent, child = context.Pipe()
                self._connection = parent
                self._process = context.Process(target=self._target, args=(child, self.settings), daemon=True)
                try:
                    self._process.start()
                finally:
                    child.close()
            self._connection.send({"query": query.strip(), "filters": filters, "top_k": top_k})
            if not self._connection.poll(max(0, end - time.monotonic())):
                self._stop()
                raise RagError("retrieval_timeout", "本地检索超时，CPU/数据库工作进程已终止")
            response = self._connection.recv()
            if "error" in response:
                raise RagError(response["error_code"], response["error"])
            response["metrics"]["total_seconds"] = time.monotonic() - started
            return response
        except (EOFError, BrokenPipeError, OSError) as exc:
            self._stop()
            raise RagError("worker_failed", "本地检索进程退出") from exc
        finally:
            self._lock.release()


_default = None


def retrieve_local(query: str, *, deadline=None):
    global _default
    if _default is None:
        _default = Retriever()
        atexit.register(_default.close)
    return _default.retrieve(query, deadline=deadline)


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("query")
    parser.add_argument("--project")
    parser.add_argument("--version")
    parser.add_argument("--top-k", type=int)
    args = parser.parse_args()
    retriever = Retriever()
    try:
        result = retriever.retrieve(args.query, top_k=args.top_k,
                                    filters={k: v for k, v in {"project": args.project, "version": args.version}.items() if v})
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        retriever.close()


if __name__ == "__main__":
    main()
