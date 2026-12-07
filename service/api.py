import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from service.models import ReportView, TaskRequest, TaskView
from service.store import TaskStore
from service.tasks import ServiceBusy, TaskManager, TERMINAL

ROOT = Path(__file__).resolve().parents[1]


def create_app(*, db_path=None, runner=None):
    @asynccontextmanager
    async def lifespan(app):
        nonlocal runner
        if runner is None:
            from agent import run_agent
            runner = run_agent
        store = TaskStore(Path(db_path or os.getenv("TECHRESEARCH_DB", ROOT / ".data/tasks.sqlite3")))
        manager = TaskManager(store, runner)
        await manager.start()
        app.state.manager = manager
        try:
            yield
        finally:
            await manager.close()

    app = FastAPI(title="TechResearch Agent", version="7.0", lifespan=lifespan)

    @app.exception_handler(sqlite3.Error)
    async def database_error(request, exc):
        return JSONResponse(status_code=503, content={"detail": "任务数据库暂时不可用"})

    @app.post("/tasks", response_model=TaskView, status_code=202)
    async def create_task(body: TaskRequest, request: Request, response: Response):
        try:
            row = await request.app.state.manager.submit(body)
        except ServiceBusy:
            raise HTTPException(503, "任务队列已满或服务正在关闭", headers={"Retry-After": "5"}) from None
        response.headers["Location"] = f"/tasks/{row['task_id']}"
        return row

    async def get_row(task_id, request):
        row = await asyncio.to_thread(request.app.state.manager.store.get, str(task_id))
        if row is None:
            raise HTTPException(404, "任务不存在")
        return row

    @app.get("/tasks/{task_id}", response_model=TaskView)
    async def get_task(task_id: UUID, request: Request):
        return await get_row(task_id, request)

    @app.get("/tasks/{task_id}/report", response_model=ReportView)
    async def get_report(task_id: UUID, request: Request):
        row = await get_row(task_id, request)
        if row["status"] not in TERMINAL:
            raise HTTPException(409, "任务尚未结束，请稍后查询")
        return row

    @app.get("/tasks/{task_id}/events")
    async def events(task_id: UUID, request: Request):
        manager = request.app.state.manager
        task_id = str(task_id)
        # Register before reading status so completion cannot fall into the gap.
        queue = manager.subscribe(task_id)
        try:
            row = await get_row(task_id, request)
        except BaseException:
            manager.unsubscribe(task_id, queue)
            raise

        def frame(event):
            return f"event: {event['event']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"

        async def stream():
            try:
                yield frame({"event": "snapshot", "task_id": task_id, "status": row["status"]})
                if row["status"] in TERMINAL:
                    yield frame({"event": "task_finished", "task_id": task_id,
                                 "status": row["status"], "error_code": row["error_code"]})
                    return
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    yield frame(event)
                    if event["event"] == "task_finished":
                        return
            finally:
                manager.unsubscribe(task_id, queue)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app


app = create_app()
