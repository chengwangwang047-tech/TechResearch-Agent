"""Real Agent runs with passive function wrappers; no API responses are simulated."""
import contextlib
import functools
import json
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from evaluation.dataset import verify_collection
from evaluation.performance import usage_summary
from evaluation.storage import append_event, digest, read_json, start_run, write_json


class EvaluationTrace:
    """Instrument the same real functions, retaining each retry and failed attempt."""
    def __init__(self, path, case_id, *, max_model_attempts, consumed=0):
        self.path, self.case_id = Path(path), case_id
        self.events, self.phase, self.logical_id = [], "decide", None
        self.model_count, self.consumed = 0, consumed
        self.max_model_attempts = max_model_attempts
        self.attempt_id = uuid4().hex
        self.logical_count = 0
        self.tool_logical_id, self.tool_logical_count = None, 0

    def emit(self, event):
        event.update(case_id=self.case_id, case_attempt_id=self.attempt_id)
        self.events.append(event)
        append_event(self.path, event)

    def timed(self, kind, function, *, record_result=False):
        @functools.wraps(function)
        def invoke(*args, **kwargs):
            if kind == "model":
                from budget import BudgetExceeded
                if self.consumed + self.model_count >= self.max_model_attempts:
                    raise BudgetExceeded("独立评测总模型尝试预算耗尽")
                self.model_count += 1
            event = {"kind": kind, "phase": self.phase, "logical_call_id": self.logical_id}
            if kind in {"search", "fetch", "retrieve_local"}:
                event["argument"] = args[0]
                event["tool_logical_call_id"] = self.tool_logical_id
            started = time.perf_counter()
            try:
                value = function(*args, **kwargs)
                event["status"] = "ok"
                if kind == "model":
                    event.update(usage=value.get("usage"), model=value.get("model"),
                                 response=value, messages_hash=digest(args[0]))
                elif record_result:
                    event["result"] = value
                return value
            except Exception as exc:
                event.update(status="failed", error_type=type(exc).__name__)
                # Project exceptions contain sanitized summaries. Never log HTTP headers/credentials.
                if type(exc).__module__ in {"http_client", "rag.errors", "budget"}:
                    event["error"] = str(exc)
                raise
            finally:
                event["seconds"] = time.perf_counter() - started
                self.emit(event)
        return invoke

    def logical_call(self, function):
        @functools.wraps(function)
        def invoke(*args, **kwargs):
            self.logical_count += 1
            previous = self.logical_id
            self.logical_id = self.logical_count
            try:
                return function(*args, **kwargs)
            finally:
                self.logical_id = previous
        return invoke

    def stage(self, phase, function):
        @functools.wraps(function)
        def invoke(*args, **kwargs):
            previous = self.phase
            self.phase = phase
            try:
                return self.timed(phase, function)(*args, **kwargs)
            finally:
                self.phase = previous
        return invoke

    def tool_call(self, function):
        @functools.wraps(function)
        def invoke(*args, **kwargs):
            self.tool_logical_count += 1
            previous = self.tool_logical_id
            self.tool_logical_id = self.tool_logical_count
            try:
                return function(*args, **kwargs)
            finally:
                self.tool_logical_id = previous
        return invoke

    @contextlib.contextmanager
    def instrument(self, local_retriever=None, *, without_local_rag=False):
        import agent
        import budget
        import planner
        import reporter
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(budget, "chat", self.timed("model", budget.chat)))
            for module in (agent, planner, reporter):
                stack.enter_context(patch.object(module, "call_llm", self.logical_call(module.call_llm)))
            for name in ("search", "fetch", "retrieve_local"):
                actual = local_retriever if name == "retrieve_local" and local_retriever else getattr(agent, name)
                if name == "retrieve_local" and without_local_rag:
                    def disabled_local(*args, **kwargs):
                        from rag.errors import RagError
                        raise RagError("tool_disabled", "消融配置已关闭本地 RAG")
                    actual = disabled_local
                stack.enter_context(patch.object(agent, name, self.timed(name, actual, record_result=True)))
            stack.enter_context(patch.object(agent, "call_tool", self.tool_call(agent.call_tool)))
            stack.enter_context(patch.object(agent, "generate_plan", self.stage("planner", agent.generate_plan)))
            stack.enter_context(patch.object(agent, "generate_report", self.stage("reporter", agent.generate_report)))
            if without_local_rag:
                stack.enter_context(patch.object(agent, "TOOLS", [t for t in agent.TOOLS
                                    if t["function"]["name"] != "retrieve_local"]))
            yield self


def summarize_trace(events, final):
    attempts = [e for e in events if e["kind"] == "model"]
    tools = [e for e in events if e["kind"] in {"search", "fetch", "retrieve_local"}]
    groups = Counter(e["logical_call_id"] for e in attempts)
    tool_groups = Counter(e["tool_logical_call_id"] for e in tools)
    tool_events = final.tool_events if final else []
    names = {"model", "planner", "reporter", "search", "fetch", "retrieve_local"}
    return {"model_attempts": len(attempts), "model_logical_calls": len(groups),
            "model_retries": sum(n - 1 for n in groups.values()),
            "tool_attempts": len(tools), "tool_attempts_by_name": dict(Counter(e["kind"] for e in tools)),
            "tool_transport_success": [sum(e["status"] == "ok" for e in tools), len(tools)],
            "tool_dispatch_success": [sum("error" not in e["result"] for e in tool_events), len(tool_events)],
            "cache_hits": sum(bool(e["result"].get("cached")) for e in tool_events),
            "cache_requests": sum(e["tool"] in {"fetch", "retrieve_local"} for e in tool_events),
            "tool_retries": sum(n - 1 for n in tool_groups.values()),
            "stage_seconds_cumulative": {name: sum(e["seconds"] for e in events if e["kind"] == name)
                                         for name in names},
            "api_usage": usage_summary(attempts),
            "note": "Stage sums overlap: reporter/planner include their model requests; local includes embedding/Qdrant"}


def evaluate_agent(manifest, cases, *, directory=None, timeout=240., max_rounds=5,
                   max_model_calls=10, max_tool_calls=10, max_total_model_attempts=30,
                   without_local_rag=False):
    from agent import run_agent
    from config import MODEL
    from rag.retriever import Retriever
    from rag.settings import Settings
    from state import ResearchState
    settings = Settings.from_env()
    if settings.model != manifest["embedding_profile"]["model"]:
        raise ValueError("Model differs from frozen corpus")
    config = {"manifest_hash": manifest["manifest_hash"], "case_ids": [c["case_id"] for c in cases],
              "cases_hash": digest(cases), "timeout": timeout, "max_rounds": max_rounds,
              "max_model_calls": max_model_calls, "max_tool_calls": max_tool_calls,
              "max_total_model_attempts": max_total_model_attempts, "without_local_rag": without_local_rag,
              "model": MODEL, "rag": {k: getattr(settings, k) for k in
                          ("mode", "collection", "model", "top_k", "score_threshold", "query_prefix")}}
    path = start_run("agent", config, directory)
    audit = verify_collection(manifest, settings) if not without_local_rag else {"status": "ablation_local_disabled"}
    write_json(path / "collection_audit.json", audit)
    all_events = path / "events.jsonl"
    consumed = sum(json.loads(line)["kind"] == "model" for line in
                   all_events.read_text().splitlines()) if all_events.exists() else 0
    retriever = Retriever(settings)
    def local(query, *, deadline=None):
        value = retriever.retrieve(query, deadline=deadline, filters={
            "project": manifest["project"], "version": manifest["version"]})
        if value["metrics"]["vector_name"] != manifest["vector_name"]:
            raise ValueError("Model fingerprint differs from frozen corpus")
        return value
    try:
        for case in cases:
            target = path / f"{case['case_id']}.json"
            if target.exists():
                continue  # Completed or failed runs are immutable; rerun in a new directory.
            trace = EvaluationTrace(all_events, case["case_id"], max_model_attempts=max_total_model_attempts,
                                    consumed=consumed)
            final, failure = None, None
            started = time.perf_counter()
            with (path / f"{case['case_id']}.log").open("a", encoding="utf-8") as log:
                with contextlib.redirect_stdout(log), trace.instrument(local, without_local_rag=without_local_rag):
                    try:
                        # Deliberately pass ONLY the original question and engineering budgets.
                        final = run_agent(ResearchState(question=case["question"], max_seconds=timeout,
                            max_rounds=max_rounds, max_model_calls=max_model_calls, max_tool_calls=max_tool_calls))
                    except Exception as exc:
                        failure = {"error_type": type(exc).__name__}
            elapsed = time.perf_counter() - started
            consumed += trace.model_count
            data = asdict(final) if final else None
            if data:
                data["allowed_urls"] = sorted(final.allowed_urls)
            row = {"case_id": case["case_id"], "question": case["question"], "category": case["category"],
                   "real_execution": True, "case_attempt_id": trace.attempt_id,
                   "status": final.status if final else "exception", "execution_success": final is not None,
                   "report_completed": bool(final and final.status == "completed"),
                   "task_success": None, "task_success_note": "Await separate semantic review; completed is not task success",
                   "elapsed_seconds": elapsed, "exit_reason": final.research_result if final else failure,
                   "state": data, "trace": summarize_trace(trace.events, final), "failure": failure,
                   "report_path": str((path / f"{case['case_id']}.md").resolve())}
            if final:
                (path / f"{case['case_id']}.md").write_text(final.report, encoding="utf-8")
            write_json(target, row)
            print(json.dumps({k: row[k] for k in ("case_id", "status", "execution_success", "elapsed_seconds")}, ensure_ascii=False), flush=True)
    finally:
        retriever.close()
    return path
