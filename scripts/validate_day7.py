"""Small live acceptance run. Uses real configured APIs; preserves every output."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate(output, port):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    database = ROOT / ".data/day7-validation" / f"{output.name}-{uuid4().hex}.sqlite3"
    environment = {**os.environ, "TECHRESEARCH_DB": str(database), "HF_HUB_OFFLINE": "1"}
    base = f"http://127.0.0.1:{port}"
    # Avoid accidentally sending real work to a pre-existing service on the chosen port.
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    process = None
    logs = []
    summary = {"base_url": base, "database": str(database), "checks": {}}

    def check(name, condition, detail=None):
        summary["checks"][name] = {"passed": bool(condition), "detail": detail}
        write_json(output / "summary.json", summary)
        if not condition:
            raise AssertionError(name)
        print(f"PASS {name}", flush=True)

    def start(label):
        nonlocal process
        log = (output / f"server-{label}.log").open("w", encoding="utf-8")
        logs.append(log)
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "service.api:app", "--host", "127.0.0.1",
             "--port", str(port), "--workers", "1"], cwd=ROOT, env=environment, stdout=log, stderr=log)
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("验收服务启动失败，详见 server 日志")
            try:
                if httpx.get(base + "/openapi.json", timeout=1).status_code == 200:
                    return
            except httpx.RequestError:
                pass
            time.sleep(0.1)
        raise TimeoutError("服务启动超时")

    def stop(*, crash=False):
        if process is not None and process.poll() is None:
            process.kill() if crash else process.terminate()
            process.wait(timeout=190)

    def create(client, body):
        response = client.post("/tasks", json=body)
        response.raise_for_status()
        return response.json()["task_id"]

    def read_events(client, task_id, filename):
        events = []
        with (output / filename).open("w", encoding="utf-8") as log:
            with client.stream("GET", f"/tasks/{task_id}/events", timeout=210) as response:
                response.raise_for_status()
                check(filename + "_content_type", response.headers["content-type"].startswith("text/event-stream"))
                for line in response.iter_lines():
                    log.write(line + "\n")
                    log.flush()
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))
                        event = events[-1]
                        print(f"SSE {event['event']} {event.get('node', event.get('tool', event.get('status', '')))}", flush=True)
                        if event["event"] == "node_started" and "status_during_execution" not in summary:
                            started = time.perf_counter()
                            row = client.get(f"/tasks/{task_id}").json()
                            summary["status_during_execution"] = {"status": row["status"], "seconds": time.perf_counter() - started}
                            check("pending_report_409", client.get(f"/tasks/{task_id}/report").status_code == 409)
        return events

    try:
        start("initial")
        with httpx.Client(base_url=base, timeout=10) as client:
            check("invalid_request_422", client.post("/tasks", json={"question": " "}).status_code == 422)
            check("unknown_task_404", client.get(f"/tasks/{uuid4()}").status_code == 404)
            question = (
                "请简洁调研 ResQ 的 requestId 幂等机制。必须先调用 retrieve_local 核对私有项目原文，"
                "再用 search 和 fetch 获取一份公开的 HTTP 请求幂等性资料进行对比。"
                "在 3 轮工具预算内完成检索，尽量同轮调用本地检索与搜索。"
                "报告引用真实来源，明确区分项目事实与通用建议。"
            )
            task_id = create(client, {"question": question})
            summary["success_task_id"] = task_id
            started = time.perf_counter()
            events = read_events(client, task_id, "success.sse")
            summary["success_elapsed_seconds"] = time.perf_counter() - started
            response = client.get(f"/tasks/{task_id}/report")
            check("report_http_200", response.status_code == 200)
            report = response.json()
            write_json(output / "success-task.json", report)
            (output / "report.md").write_text(report["report"] or "", encoding="utf-8")
            check("real_agent_succeeded", report["status"] == "succeeded", report["agent_status"])
            actual_tools = [e["tool"] for e in events if e["event"] == "tool_completed" and e["ok"]]
            check("real_local_search_fetch_events", {"retrieve_local", "search", "fetch"} <= set(actual_tools), actual_tools)
            check("plan_and_report_events", any(e.get("plan") for e in events) and
                  any(e.get("node") == "reporter" for e in events))
            check("terminal_event", events[-1]["event"] == "task_finished" and events[-1]["status"] == "succeeded")
            check("responsive_while_running", summary["status_during_execution"]["status"] == "running" and
                  summary["status_during_execution"]["seconds"] < 2, summary["status_during_execution"])
            limited = create(client, {"question": "验证整体超时", "max_seconds": 0.000001, "max_model_calls": 1})
            read_events(client, limited, "timeout.sse")
            limited_row = client.get(f"/tasks/{limited}/report").json()
            write_json(output / "timeout-task.json", limited_row)
            check("deadline_failure_and_partial_report", limited_row["status"] == "failed" and
                  limited_row["agent_status"] == "limited" and bool(limited_row["report"]))
            stop()
            start("graceful-restart")
            persisted = client.get(f"/tasks/{task_id}/report").json()
            check("graceful_restart_preserves_report", persisted == report)

            # One additional bounded real task is intentionally interrupted; queued tasks make no API calls.
            interrupted = create(client, {"question": "请制定 HTTP 幂等性调研计划", "max_model_calls": 1})
            for _ in range(100):
                if client.get(f"/tasks/{interrupted}").json()["status"] == "running":
                    break
                time.sleep(0.01)
            waiting = [create(client, {"question": f"重启验证等待任务 {index}", "max_model_calls": 1}) for index in range(8)]
            check("bounded_queue_real_503", client.post("/tasks", json={"question": "overflow"}).status_code == 503)
            before = [client.get(f"/tasks/{identifier}").json() for identifier in [interrupted, *waiting]]
            write_json(output / "before-crash.json", before)
            check("running_and_queued_before_crash", before[0]["status"] == "running" and
                  all(row["status"] == "queued" for row in before[1:]))
            stop(crash=True)
            start("crash-restart")
            recovered = [client.get(f"/tasks/{row['task_id']}").json() for row in before]
            write_json(output / "after-crash.json", recovered)
            check("unfinished_marked_failed_after_restart", all(row["status"] == "failed" and
                  row["error_code"] == "service_restarted" for row in recovered), len(recovered))
            check("crash_restart_preserves_report", client.get(f"/tasks/{task_id}/report").json() == report)
            summary["report_sha256"] = hashlib.sha256(report["report"].encode()).hexdigest()
        with (output / "mcp-client.jsonl").open("w", encoding="utf-8") as out, \
                (output / "mcp-stderr.log").open("w", encoding="utf-8") as err:
            result = subprocess.run([sys.executable, "-m", "mcp_demo.client", "ResQ requestId 幂等如何处理重复预约请求？"],
                                    cwd=ROOT, env=environment, stdout=out, stderr=err, timeout=60)
        check("mcp_real_client_exit_0", result.returncode == 0)
        text = (output / "mcp-client.jsonl").read_text(encoding="utf-8")
        discovery, payload = text.split("\n", 1)
        tools, call = json.loads(discovery), json.loads(payload)
        check("mcp_discovery", any(tool["name"] == "retrieve_local" for tool in tools["tools"]))
        structured = call.get("structuredContent") or {}
        check("mcp_real_qdrant_results", not call.get("isError") and bool(structured.get("results")) and
              structured.get("metrics", {}).get("mode") == "server",
              {"chunks": len(structured.get("results", [])), "metrics": structured.get("metrics")})
        summary["completed"] = True
        write_json(output / "summary.json", summary)
    finally:
        stop()
        for log in logs:
            log.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/day7/acceptance")
    parser.add_argument("--port", type=int, default=8017)
    arguments = parser.parse_args()
    validate(arguments.output, arguments.port)
