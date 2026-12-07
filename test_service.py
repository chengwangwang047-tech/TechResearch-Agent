import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from test_agent import FETCH, PLAN, URL, agent, fetch_result, response, tool_call
from test_rag import RESULT
from service.api import create_app
from service.models import TaskRequest
from service.store import TaskStore
from service.tasks import ServiceBusy, TaskManager
from state import ResearchState
from rag.errors import RagError
from http_client import FatalError


def success(state, *, on_event=None):
    state.status, state.report = "completed", "真实执行器替身的报告"
    return state


class TaskManagerTests(unittest.IsolatedAsyncioTestCase):
    async def make_manager(self, runner=success, *, queue_size=8):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        manager = TaskManager(TaskStore(Path(temporary.name) / "tasks.sqlite3"), runner, queue_size=queue_size)
        await manager.start()
        self.addAsyncCleanup(manager.close)
        return manager

    async def test_bounded_queue_serial_execution_and_responsive_loop(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        active = maximum = 0

        def runner(state, *, on_event):
            nonlocal active, maximum
            active += 1
            maximum = max(maximum, active)
            started.set()
            release.wait(3)
            active -= 1
            return success(state)

        manager = await self.make_manager(runner, queue_size=1)
        first = await manager.submit(TaskRequest(question="first"))
        self.assertTrue(await asyncio.to_thread(started.wait, 1))
        second = await manager.submit(TaskRequest(question="second"))
        with self.assertRaises(ServiceBusy):
            await manager.submit(TaskRequest(question="overflow"))
        row = await asyncio.wait_for(asyncio.to_thread(manager.store.get, first["task_id"]), 1)
        self.assertEqual(row["status"], "running")
        self.assertEqual((await asyncio.to_thread(manager.store.get, second["task_id"]))["status"], "queued")
        release.set()
        await asyncio.wait_for(manager.queue.join(), 2)
        self.assertEqual(maximum, 1)
        self.assertEqual((await asyncio.to_thread(manager.store.get, second["task_id"]))["status"], "succeeded")

    async def test_exception_is_redacted_and_worker_continues(self):
        def runner(state, *, on_event):
            if state.question == "bad":
                raise RuntimeError("credential-must-not-appear")
            return success(state)

        manager = await self.make_manager(runner)
        failed = await manager.submit(TaskRequest(question="bad"))
        good = await manager.submit(TaskRequest(question="good"))
        await asyncio.wait_for(manager.queue.join(), 2)
        row = await asyncio.to_thread(manager.store.get, failed["task_id"])
        self.assertEqual((row["status"], row["error_code"]), ("failed", "execution_failed"))
        self.assertNotIn("credential", row["error"])
        self.assertEqual((await asyncio.to_thread(manager.store.get, good["task_id"]))["status"], "succeeded")

    async def test_limited_agent_keeps_partial_report_and_reason(self):
        def runner(state, *, on_event):
            state.status, state.report, state.research_result = "limited", "部分报告", "预算耗尽"
            return state

        manager = await self.make_manager(runner)
        task = await manager.submit(TaskRequest(question="limited"))
        await asyncio.wait_for(manager.queue.join(), 2)
        row = await asyncio.to_thread(manager.store.get, task["task_id"])
        self.assertEqual((row["status"], row["agent_status"], row["report"], row["error"]),
                         ("failed", "limited", "部分报告", "预算耗尽"))

    async def test_progress_arrives_before_agent_finishes_and_unsubscribe_cleans_up(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def runner(state, *, on_event):
            on_event({"event": "node_started", "node": "planner"})
            release.wait(3)
            return success(state)

        manager = await self.make_manager(runner)
        task = await manager.submit(TaskRequest(question="progress"))
        queue = manager.subscribe(task["task_id"])
        event = await asyncio.wait_for(queue.get(), 1)
        if event["event"] == "task_started":
            event = await asyncio.wait_for(queue.get(), 1)
        self.assertEqual(event["node"], "planner")
        self.assertEqual((await asyncio.to_thread(manager.store.get, task["task_id"]))["status"], "running")
        manager.unsubscribe(task["task_id"], queue)
        self.assertFalse(manager.subscribers)
        release.set()

    async def test_slow_subscriber_has_bounded_buffer_and_retains_terminal_event(self):
        manager = await self.make_manager()
        queue = manager.subscribe("test")
        for _ in range(100):
            manager.publish("test", {"event": "node_started"})
        manager.publish("test", {"event": "task_finished"})
        self.assertEqual(queue.qsize(), 64)
        events = [queue.get_nowait() for _ in range(64)]
        self.assertEqual(events[-1]["event"], "task_finished")
        manager.unsubscribe("test", queue)

    async def test_shutdown_fails_waiting_tasks_and_drains_running_thread(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        calls = []

        def runner(state, *, on_event):
            calls.append(state.question)
            started.set()
            release.wait(3)
            return success(state)

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        manager = TaskManager(TaskStore(Path(temporary.name) / "tasks.sqlite3"), runner)
        await manager.start()
        await manager.submit(TaskRequest(question="running"))
        self.assertTrue(await asyncio.to_thread(started.wait, 1))
        pending = await manager.submit(TaskRequest(question="waiting"))
        closing = asyncio.create_task(manager.close())
        for _ in range(100):
            row = await asyncio.to_thread(manager.store.get, pending["task_id"])
            if row["status"] == "failed":
                break
            await asyncio.sleep(0.005)
        self.assertEqual(row["error_code"], "service_shutdown")
        self.assertFalse(closing.done())
        release.set()
        await asyncio.wait_for(closing, 2)
        self.assertEqual(calls, ["running"])


class PersistenceTests(unittest.TestCase):
    def test_restart_preserves_history_and_fails_both_unfinished_states(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tasks.sqlite3"
            store = TaskStore(path)
            store.initialize()
            done, running, queued = [store.create(question)["task_id"] for question in ("done", "running", "queued")]
            store.finish(done, status="succeeded", report="持久化报告", agent_status="completed")
            store.start(running)
            restarted = TaskStore(path)
            restarted.initialize()
            self.assertEqual((restarted.get(done)["status"], restarted.get(done)["report"]), ("succeeded", "持久化报告"))
            for task_id in (running, queued):
                self.assertEqual((restarted.get(task_id)["status"], restarted.get(task_id)["error_code"]),
                                 ("failed", "service_restarted"))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "tasks.sqlite3"

    def test_validation_rejects_bad_questions_budgets_and_ids(self):
        with TestClient(create_app(db_path=self.path, runner=success)) as client:
            invalid = [{"question": " "}, {"question": 123}, {"question": "x" * 2001},
                       {"question": "ok", "max_seconds": 181}, {"question": "ok", "max_seconds": 0},
                       {"question": "ok", "max_model_calls": 9}, {"question": "ok", "max_tool_calls": -1},
                       {"question": "ok", "max_rounds": True}, {"question": "ok", "extra": 1}]
            for body in invalid:
                with self.subTest(body=body):
                    self.assertEqual(client.post("/tasks", json=body).status_code, 422)
            self.assertEqual(client.get("/tasks/not-a-uuid").status_code, 422)
            for suffix in ("", "/report", "/events"):
                self.assertEqual(client.get(f"/tasks/{uuid4()}{suffix}").status_code, 404)

    def test_create_status_report_and_terminal_sse(self):
        with TestClient(create_app(db_path=self.path, runner=success)) as client:
            response_ = client.post("/tasks", json={"question": "  问题  "})
            self.assertEqual(response_.status_code, 202)
            row = response_.json()
            self.assertEqual((row["status"], row["question"]), ("queued", "问题"))
            self.assertEqual(response_.headers["location"], f"/tasks/{row['task_id']}")
            task_id = row["task_id"]
            events = client.get(f"/tasks/{task_id}/events")
            self.assertIn("text/event-stream", events.headers["content-type"])
            self.assertIn("event: task_finished", events.text)
            self.assertEqual(client.get(f"/tasks/{task_id}").json()["status"], "succeeded")
            self.assertEqual(client.get(f"/tasks/{task_id}/report").json()["report"], "真实执行器替身的报告")
            self.assertFalse(client.app.state.manager.subscribers)

    def test_report_pending_returns_conflict(self):
        with TestClient(create_app(db_path=self.path, runner=success)) as client:
            row = client.app.state.manager.store.create("queued without execution")
            self.assertEqual(client.get(f"/tasks/{row['task_id']}/report").status_code, 409)

    def test_queue_full_returns_service_unavailable(self):
        with TestClient(create_app(db_path=self.path, runner=success)) as client:
            with patch.object(client.app.state.manager, "submit", side_effect=ServiceBusy):
                response_ = client.post("/tasks", json={"question": "overflow"})
            self.assertEqual(response_.status_code, 503)
            self.assertEqual(response_.headers["retry-after"], "5")


class GraphProgressTests(unittest.TestCase):
    def test_stopped_batch_does_not_report_skipped_tools_as_executed(self):
        events = []
        state = ResearchState("问题", messages=[{"tool_calls": [
            tool_call("retrieve_local", "first", query="幂等"),
            tool_call("search", "skipped", query="HTTP"),
        ]}])
        with patch("agent.execute_tool", side_effect=FatalError("权限异常")) as execute:
            update = agent.tools_node(state, on_event=events.append)
        self.assertEqual(execute.call_count, 1)
        self.assertEqual([event["tool"] for event in events], ["retrieve_local", "retrieve_local"])
        self.assertFalse(events[-1]["ok"])
        self.assertEqual((update["status"], len(update["tool_events"])), ("failed", 2))

    def test_real_graph_events_surround_actual_tool_execution(self):
        events = []

        def retrieve(query, *, deadline):
            self.assertEqual(events[-1], {"event": "tool_started", "tool": "retrieve_local"})
            return RESULT

        script = [PLAN, response(calls=[tool_call("retrieve_local", "local", query="幂等"),
                                       tool_call("search", "web", query="idempotency")]),
                  response(calls=[FETCH]), response("资料足够"), response("结论 [S1][S2]")]
        with patch("budget.chat", side_effect=script), patch("agent.retrieve_local", side_effect=retrieve), \
                patch("agent.search", return_value=[{"url": URL}]), patch("agent.fetch", side_effect=fetch_result):
            final = agent.run_agent(ResearchState("问题"), on_event=events.append)
        self.assertEqual(final.status, "completed")
        self.assertEqual([event["tool"] for event in events if event["event"] == "tool_completed"],
                         ["retrieve_local", "search", "fetch"])
        self.assertEqual(events[0], {"event": "node_started", "node": "planner"})
        self.assertTrue(next(event for event in events if event.get("plan")))
        self.assertEqual(events[-1], {"event": "node_completed", "node": "reporter"})


class McpContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_exposes_structured_results_and_retrieval_error_codes(self):
        from mcp_demo.server import mcp

        tools = await mcp.list_tools()
        self.assertEqual(tools[0].name, "retrieve_local")
        self.assertEqual(tools[0].outputSchema["type"], "object")
        with patch("mcp_demo.server.local_retrieve", return_value=RESULT):
            _, structured = await mcp.call_tool("retrieve_local", {"query": "幂等"})
        self.assertEqual(structured, RESULT)
        with patch("mcp_demo.server.local_retrieve", side_effect=RagError("qdrant_unavailable", "Qdrant 无法连接")):
            _, structured = await mcp.call_tool("retrieve_local", {"query": "幂等"})
        self.assertEqual(structured["error_code"], "qdrant_unavailable")


if __name__ == "__main__":
    unittest.main()
