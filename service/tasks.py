"""One Agent at a time, eight waiting tasks, live-only SSE fan-out."""
import asyncio
from collections import defaultdict
from collections.abc import Callable

from service.models import TaskRequest
from service.store import TaskStore, utc_now
from state import ResearchState

TERMINAL = {"succeeded", "failed"}


class ServiceBusy(Exception):
    pass


class TaskManager:
    def __init__(self, store: TaskStore, runner: Callable, *, queue_size=8):
        self.store = store
        self.runner = runner
        self.queue = asyncio.Queue(maxsize=queue_size)
        self.subscribers = defaultdict(set)
        self.submission_lock = asyncio.Lock()
        self.accepting = False

    async def start(self):
        await asyncio.to_thread(self.store.initialize)
        self.accepting = True
        self.worker = asyncio.create_task(self._worker(), name="research-worker")

    async def submit(self, request: TaskRequest):
        async with self.submission_lock:
            if not self.accepting or self.worker.done() or self.queue.full():
                raise ServiceBusy()
            row = await asyncio.to_thread(self.store.create, request.question)
            self.queue.put_nowait((row["task_id"], request))
            return row

    def publish(self, task_id, event):
        event = {**event, "task_id": task_id, "at": utc_now()}
        for queue in tuple(self.subscribers.get(task_id, ())):
            # A slow reader loses old progress rather than growing memory indefinitely.
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)

    def subscribe(self, task_id):
        queue = asyncio.Queue(maxsize=64)
        self.subscribers[task_id].add(queue)
        return queue

    def unsubscribe(self, task_id, queue):
        self.subscribers[task_id].discard(queue)
        if not self.subscribers[task_id]:
            del self.subscribers[task_id]

    async def _execute(self, task_id, request):
        await asyncio.to_thread(self.store.start, task_id)
        self.publish(task_id, {"event": "task_started", "status": "running"})
        loop = asyncio.get_running_loop()

        def on_event(event):
            loop.call_soon_threadsafe(self.publish, task_id, event)

        try:
            # The existing Agent owns execution deadlines, retries and call budgets.
            result = await asyncio.to_thread(self.runner, ResearchState(**request.model_dump()), on_event=on_event)
            succeeded = result.status == "completed"
            await asyncio.to_thread(
                self.store.finish, task_id, status="succeeded" if succeeded else "failed",
                agent_status=result.status, report=result.report,
                error_code=None if succeeded else ("agent_limited" if result.status == "limited" else "agent_failed"),
                error=None if succeeded else result.research_result,
            )
        except Exception as exc:
            # Do not expose exception text: third-party errors may contain URLs or credentials.
            await asyncio.to_thread(self.store.finish, task_id, status="failed",
                                    error_code="execution_failed", error=f"任务执行异常：{type(exc).__name__}")
        row = await asyncio.to_thread(self.store.get, task_id)
        self.publish(task_id, {"event": "task_finished", "status": row["status"],
                               "agent_status": row["agent_status"], "error_code": row["error_code"]})

    async def _worker(self):
        while True:
            item = await self.queue.get()
            try:
                if item is None:
                    return
                await self._execute(*item)
            finally:
                self.queue.task_done()

    async def close(self):
        async with self.submission_lock:
            self.accepting = False
            waiting = []
            while not self.queue.empty():
                waiting.append(self.queue.get_nowait()[0])
                self.queue.task_done()
            for task_id in waiting:
                await asyncio.to_thread(self.store.finish, task_id, status="failed",
                                        error_code="service_shutdown", error="服务关闭，等待任务已终止")
                self.publish(task_id, {"event": "task_finished", "status": "failed", "error_code": "service_shutdown"})
            self.queue.put_nowait(None)
        # Cancelling to_thread would leave the synchronous Agent running. Drain it instead.
        await self.worker
