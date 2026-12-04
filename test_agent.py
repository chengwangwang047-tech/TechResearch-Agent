import json
import os
import unittest
from dataclasses import replace
from importlib.util import find_spec
from unittest.mock import Mock, patch

with patch.dict(os.environ, {
    "DEEPSEEK_API_KEY": "mock-key",
    "DEEPSEEK_BASE_URL": "https://example.invalid",
    "DEEPSEEK_MODEL": "mock-model",
    "PYTHON_DOTENV_DISABLED": "1",
}):
    import agent
    from budget import BudgetExceeded, call_llm
    from http_client import FatalError, RetryableError
    from state import ResearchState


URL = "https://example.invalid/redis"
OTHER_URL = "https://example.invalid/mysql"


def response(content=None, *, calls=None, finish_reason=None):
    message = {"role": "assistant", "content": content}
    if calls is not None:
        message["tool_calls"] = calls
    if finish_reason is None:
        finish_reason = "tool_calls" if calls else "stop"
    return {
        "message": message,
        "finish_reason": finish_reason,
        "usage": {"total_tokens": 10},
    }


def tool_call(name, call_id, **args):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def fetch_result(url, *, deadline=None):
    return {"url": url, "title": "测试来源", "content": "测试网页正文"}


PLAN = response('{"plan": ["核对两种机制"]}')
SEARCH = tool_call("search", "call_search", query="Redis MySQL")
FETCH = tool_call("fetch", "call_fetch", url=URL)


class NodeTests(unittest.TestCase):
    def test_search_retry_success(self):
        with (
            patch("agent.search", side_effect=[
                RetryableError("超时"),
                [{"url": URL}]
            ]) as search,
            patch("http_client.time.sleep")
        ):
            result = agent.execute_tool(self.state, SEARCH)

        self.assertEqual(search.call_count, 2)
        self.assertEqual(self.state.search_calls, 2)
        self.assertIn("results", result)
        self.assertIn(URL, self.state.allowed_urls)


    def test_fetch_retry_respects_total_budget(self):
        self.state.allowed_urls.add(URL)
        self.state.max_tool_calls = 1

        with patch(
            "agent.fetch",
            side_effect=RetryableError("超时")
        ) as fetch:
            result = agent.execute_tool(self.state, FETCH)

        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(self.state.fetch_calls, 1)
        self.assertIn("预算", result["error"])
        self.assertEqual(self.state.evidence, [])


    def test_fatal_tool_error_stops_graph(self):
        with (
            patch("budget.chat", side_effect=[
                PLAN,
                response(calls=[SEARCH, FETCH])
            ]) as chat,
            patch("agent.search", side_effect=FatalError("认证失败")),
            patch("agent.fetch") as fetch
        ):
            final = agent.run_agent(self.state)

        self.assertEqual(final.status, "failed")
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(final.search_calls, 1)
        self.assertIn("认证失败", final.report)
        fetch.assert_not_called()

    def test_retry_success(self):
        with (
            patch("budget.chat", side_effect=[
                RetryableError("超时"),
                response("成功")
            ]) as chat,
            patch("http_client.time.sleep")
        ):
            result = call_llm(self.state, [])

        self.assertEqual(chat.call_count, 2)
        self.assertEqual(self.state.llm_calls, 2)
        self.assertEqual(result["message"]["content"], "成功")
    def test_retry_respects_budget(self):
        self.state.llm_calls = 7

        with patch(
            "budget.chat",
            side_effect=RetryableError("超时")
        ) as chat:

            with self.assertRaises(BudgetExceeded):
                call_llm(self.state, [])

        self.assertEqual(chat.call_count, 1)
        self.assertEqual(self.state.llm_calls, 8)
    def test_fatal_error_no_retry(self):
        with patch(
            "budget.chat",
            side_effect=FatalError("认证失败")
        ) as chat:

            with self.assertRaises(FatalError):
                call_llm(self.state, [])

        self.assertEqual(chat.call_count, 1)
        self.assertEqual(self.state.llm_calls, 1)
    def test_unregistered_url_is_rejected(self):
        with patch("agent.fetch") as fetch:
            result = agent.execute_tool(self.state, FETCH)

        self.assertIn("URL 未登记", result["error"])
        fetch.assert_not_called()
        self.assertEqual(self.state.fetch_calls, 0)
        self.assertEqual(self.state.evidence, [])

    def setUp(self):
        self.state = ResearchState("预约系统如何协调并发？")

    def plan(self):
        with patch("budget.chat", return_value=PLAN):
            return replace(self.state, **agent.plan_node(self.state))

    def test_planner_returns_plan_and_replaces_message_history(self):
        planned = self.plan()
        self.assertEqual(planned.plan, ["核对两种机制"])
        self.assertEqual(planned.llm_calls, 1)
        self.assertEqual([item["role"] for item in planned.messages], ["system", "user"])
        self.assertEqual(self.state.llm_calls, 0)
        self.assertEqual(self.state.messages, [])
        self.assertEqual(agent.after_plan(planned), "research")

    def test_invalid_plan_produces_report_without_extra_model_call(self):
        with patch("budget.chat", return_value=response('{"plan": []}')) as chat:
            failed = replace(self.state, **agent.plan_node(self.state))
            report = agent.report_node(failed)
        self.assertEqual(chat.call_count, 1)
        self.assertEqual(agent.after_plan(failed), "report")
        self.assertEqual(report["status"], "failed")
        self.assertIn("研究计划生成失败：ValueError", report["report"])

    def test_call_llm_enforces_global_limit_before_chat(self):
        self.state.llm_calls = 8
        with patch("budget.chat") as chat:
            with self.assertRaises(BudgetExceeded):
                call_llm(self.state, [], max_calls=100)
        chat.assert_not_called()
        self.assertEqual(self.state.llm_calls, 8)

    def test_decision_uses_updated_prompt_without_polluting_history(self):
        planned = self.plan()
        with patch("budget.chat", return_value=response(calls=[SEARCH])) as chat:
            update = agent.decide_node(planned)
        sent = chat.call_args.args[0]
        self.assertIn("剩余研究阶段模型调用次数：6", sent[0]["content"])
        self.assertIn("剩余工具总调用次数：10", sent[0]["content"])
        self.assertEqual(update["messages"][:2], planned.messages)
        self.assertNotIn("剩余", planned.messages[0]["content"])
        self.assertEqual(update["llm_calls"], 2)
        self.assertEqual(agent.after_decision(replace(planned, **update)), "tool_batch")

    def test_tool_batch_reuses_ids_and_numbers_distinct_evidence(self):
        planned = self.plan()
        calls = [SEARCH, FETCH, tool_call("fetch", "duplicate", url=URL),
                 tool_call("fetch", "another", url=OTHER_URL)]
        state = replace(planned, messages=[*planned.messages, response(calls=calls)["message"]])
        with (
            patch("agent.search", return_value=[{"url": URL},{"url": OTHER_URL}]) as search,
            patch("agent.fetch", side_effect=fetch_result) as fetch,
        ):
            update = agent.tools_node(state)

        self.assertEqual((search.call_count, fetch.call_count), (1, 2))
        self.assertEqual((update["rounds"], update["search_calls"], update["fetch_calls"]), (1, 1, 2))
        self.assertEqual(update["allowed_urls"], {URL, OTHER_URL})
        self.assertEqual(state.allowed_urls, set())
        self.assertEqual([item["source_id"] for item in update["evidence"]], ["S1", "S2"])
        self.assertEqual(state.evidence, [])
        self.assertEqual(state.fetch_calls, 0)
        self.assertEqual(len(state.messages), 3)
        replies = update["messages"][3:]
        self.assertEqual([item["tool_call_id"] for item in replies], [call["id"] for call in calls])
        self.assertEqual([json.loads(item["content"])["source_id"] for item in replies[1:]],
                         ["S1", "S1", "S2"])

    def test_tool_validation_and_individual_limits(self):
        self.state.allowed_urls.add(URL)
        self.state.search_calls = 4
        self.state.fetch_calls = 6
        malformed = tool_call("search", "bad_json", query="Redis")
        malformed["function"]["arguments"] = "{"
        cases = [
            (malformed, "工具调用格式错误"),
            (tool_call("search", "empty", query=""), "search 参数非法"),
            (tool_call("search", "extra", query="Redis", limit=2), "search 参数非法"),
            (tool_call("fetch", "bad_type", url=123), "fetch 参数非法"),
            (tool_call("unknown", "unknown"), "未知工具"),
            (SEARCH, "搜索次数已耗尽"),
            (FETCH, "网页读取次数已耗尽"),
        ]
        with patch("agent.search") as search, patch("agent.fetch") as fetch:
            for call, error in cases:
                with self.subTest(call=call["id"]):
                    self.assertIn(error, agent.execute_tool(self.state, call)["error"])
        search.assert_not_called()
        fetch.assert_not_called()
        self.assertEqual((self.state.search_calls, self.state.fetch_calls), (4, 6))

    def test_round_total_and_model_limits_return_to_report(self):
        planned = self.plan()
        cases = [
            (replace(planned, rounds=5), "轮数上限", 2, 1),
            (replace(planned, search_calls=4, fetch_calls=6), "工具调用预算", 2, 1),
            (replace(planned, llm_calls=6), "模型预算耗尽", 7, 1),
            (replace(planned, llm_calls=7), "模型预算耗尽", 7, 0),
        ]
        for state, reason, count, calls in cases:
            with self.subTest(reason=reason, count=count, attempts=calls):
                with patch("budget.chat", return_value=response(calls=[SEARCH])) as chat:
                    update = agent.decide_node(state)
                    stopped = replace(state, **update)
                    report = agent.report_node(stopped)
                self.assertEqual(agent.after_decision(stopped), "report")
                self.assertEqual(report["status"], "limited")
                self.assertIn(reason, report["report"])
                self.assertEqual(len(stopped.messages), 2)
                self.assertEqual((report["llm_calls"], chat.call_count), (count, calls))

    def test_malformed_tool_ids_stop_before_tools(self):
        planned = self.plan()
        for calls in ([SEARCH, SEARCH], [{"function": SEARCH["function"]}]):
            with self.subTest(calls=calls):
                with patch("budget.chat", return_value=response(calls=calls)):
                    update = agent.decide_node(planned)
                self.assertEqual(update["status"], "failed")
                self.assertIn("ID", update["research_result"])
                self.assertNotIn("messages", update)

    def test_model_exception_and_truncation_charge_budget_without_retry(self):
        planned = self.plan()
        cases = [
            (Mock(side_effect=TimeoutError), "模型调用失败：TimeoutError"),
            (Mock(return_value=response(finish_reason="length")), "长度限制"),
        ]
        for stub, reason in cases:
            with self.subTest(reason=reason):
                with patch("budget.chat", stub):
                    failed = replace(planned, **agent.decide_node(planned))
                    report = agent.report_node(failed)
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["llm_calls"], 2)
                self.assertIn(reason, report["report"])
                stub.assert_called_once()

    def test_reporter_uses_reserved_eighth_call_and_falls_back_on_error(self):
        state = replace(self.state, status="research_done", llm_calls=7, evidence=[
            {**fetch_result(URL), "source_id": "S1"}
        ])
        cases = [
            (Mock(return_value=response("结论 [S1]")), "completed"),
            (Mock(side_effect=TimeoutError), "failed"),
        ]
        for stub, status in cases:
            with self.subTest(status=status):
                with patch("budget.chat", stub):
                    report = agent.report_node(state)
                self.assertEqual((report["status"], report["llm_calls"]), (status, 8))
                self.assertIn("[S1]", report["report"])
                stub.assert_called_once()
        with patch("budget.chat") as chat:
            report = agent.report_node(replace(state, llm_calls=8))
        self.assertEqual((report["status"], report["llm_calls"]), ("limited", 8))
        self.assertIn("LLM调用次数已耗尽", report["report"])
        chat.assert_not_called()


@unittest.skipUnless(find_spec("langgraph"), "需要安装 requirements.txt 中的 LangGraph")
class GraphTests(unittest.TestCase):
    def test_graph_search_fetch_and_report_without_duplicate_state(self):
        script = [
            PLAN, response(calls=[SEARCH]), response(calls=[FETCH]),
            response(calls=[tool_call("fetch", "repeat", url=URL),
                            tool_call("fetch", "new_source", url=OTHER_URL)]),
            response("证据已足够"), response("## 比较\n结论 [S1][S2]\n## 局限性"),
        ]
        state = ResearchState("预约系统如何协调并发？")
        with (
            patch("budget.chat", side_effect=script) as chat,
            patch("agent.search", return_value=[{"url": URL},{"url": OTHER_URL}]) as search,
            patch("agent.fetch", side_effect=fetch_result) as fetch,
        ):
            graph = agent.build_graph()
            trace = list(graph.stream(vars(state), stream_mode="updates"))

        self.assertEqual([next(iter(update)) for update in trace],
                         ["planner", "decide", "tools", "decide", "tools",
                          "decide", "tools", "decide", "reporter"])
        self.assertEqual((chat.call_count, search.call_count, fetch.call_count), (6, 1, 2))
        sent_after_search = chat.call_args_list[2].args[0]
        self.assertEqual(sent_after_search[-1]["tool_call_id"], "call_search")
        sent_after_fetch = chat.call_args_list[4].args[0]
        self.assertEqual([msg["tool_call_id"] for msg in sent_after_fetch if msg["role"] == "tool"],
                         ["call_search", "call_fetch", "repeat", "new_source"])
        self.assertEqual(len(sent_after_fetch), 9)
        self.assertEqual(sent_after_fetch[0]["content"].count("剩余搜索次数"), 1)
        reporter_input = json.loads(chat.call_args_list[5].args[0][1]["content"])
        self.assertEqual([item["source_id"] for item in reporter_input["evidence"]], ["S1", "S2"])
        report = trace[-1]["reporter"]
        self.assertEqual((report["status"], report["llm_calls"]), ("completed", 6))
        self.assertIn("研究轮数：3", report["report"])
        self.assertIn("网页读取次数：2", report["report"])
        self.assertEqual(vars(state), vars(ResearchState(state.question)))

    def test_tool_error_returns_to_model_then_local_report(self):
        with (
            patch("budget.chat", side_effect=[
                PLAN, response(calls=[FETCH]), response("未获得正文"),
            ]) as chat,
            patch("agent.fetch", side_effect=TimeoutError) as fetch,
        ):
            final = agent.run_agent(ResearchState("问题", allowed_urls={URL}))

        self.assertEqual((chat.call_count, fetch.call_count), (3, 1))
        self.assertEqual((final.status, final.llm_calls, final.fetch_calls), ("limited", 3, 1))
        self.assertEqual(final.evidence, [])
        reply = chat.call_args_list[2].args[0][-1]
        self.assertEqual(reply["tool_call_id"], "call_fetch")
        self.assertIn("TimeoutError", reply["content"])
        self.assertIn("未获取有效网页证据", final.report)

    def test_graph_stops_before_tool_batch_exceeds_budget(self):
        with patch("budget.chat", side_effect=[PLAN, response(calls=[SEARCH])]) as chat:
            with patch("agent.search") as search:
                final = agent.run_agent(ResearchState("问题", max_tool_calls=0))
        search.assert_not_called()
        self.assertEqual((chat.call_count, final.rounds, final.llm_calls), (2, 0, 2))
        self.assertEqual(final.status, "limited")
        self.assertIn("达到工具调用预算限制", final.report)


if __name__ == "__main__":
    unittest.main()
