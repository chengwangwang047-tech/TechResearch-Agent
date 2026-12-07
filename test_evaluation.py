"""Offline tests only: numerical metrics, lexical edges, frozen labels and Judge validation."""
import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from evaluation.bm25_retriever import BM25Retriever
from evaluation.dataset import load_cases, load_manifest
from evaluation.metrics import aggregate_retrieval, retrieval_metrics
from evaluation.performance import latency_stats, usage_summary
from evaluation.storage import start_run, write_json
from evaluation.judge import (JUDGE_PROMPT, citation_validity, judge_report, quality_metrics,
                              validate_judgment)
from evaluation.fusion import reciprocal_rank_fusion


class RetrievalMetricTests(unittest.TestCase):
    def test_all_relevant_and_first_rank(self):
        result = retrieval_metrics(["a", "b", "c"], ["a", "b", "c"])
        for name in ("hit_rate", "precision", "recall", "mrr", "ndcg"):
            self.assertEqual(result[name], 1)

    def test_partial_recall_and_last_rank(self):
        result = retrieval_metrics(["x", "y", "a"], ["a", "b"])
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["recall"], .5)
        self.assertEqual(result["precision"], 1 / 3)
        self.assertEqual(result["mrr"], 1 / 3)
        self.assertAlmostEqual(result["ndcg"], .5 / (1 + 1 / math.log2(3)))

    def test_no_relevant(self):
        result = retrieval_metrics(["x", "y", "z"], ["a"])
        self.assertTrue(all(result[name] == 0 for name in ("hit_rate", "precision", "recall", "mrr", "ndcg")))

    def test_duplicates_consume_positions_without_double_credit(self):
        result = retrieval_metrics(["a", "a", "b", "c"], ["a", "b", "c", "c"])
        self.assertEqual((result["hits"], result["relevant"], result["returned"]), (2, 3, 3))
        self.assertAlmostEqual(result["ndcg"], 1.5 / (1 + 1 / math.log2(3) + .5))

    def test_empty_result_is_valid_miss(self):
        result = retrieval_metrics([], ["a"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["precision"], 0)

    def test_empty_ground_truth_is_excluded(self):
        result = retrieval_metrics(["a"], [])
        self.assertEqual(result["status"], "no_ground_truth")
        self.assertIsNone(result["recall"])
        self.assertIsNone(result["ndcg"])

    def test_fewer_results_still_divides_by_k(self):
        result = retrieval_metrics(["a"], ["a", "b"], 3)
        self.assertEqual((result["precision"], result["recall"], result["returned"]), (1 / 3, .5, 1))

    def test_outside_k_is_not_counted(self):
        self.assertEqual(retrieval_metrics(["x", "a"], ["a"], 1)["hit_rate"], 0)

    def test_invalid_k(self):
        for k in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                retrieval_metrics([], [], k)

    def test_failure_is_distinct_from_empty_and_no_truth(self):
        records = [{"case_id": "x", "status": "ok", "metrics": retrieval_metrics([], ["a"])},
                   {"case_id": "y", "status": "failed", "metrics": None},
                   {"case_id": "z", "status": "ok", "metrics": retrieval_metrics([], [])}]
        result = aggregate_retrieval(records)
        self.assertEqual((result["planned"], result["evaluated"], result["failed"], result["no_ground_truth"]), (3, 1, 1, 1))
        self.assertEqual(result["coverage"], 1 / 3)


class BM25Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = [{"chunk_id": "b", "content": "requestId ownerToken Redisson 幂等登记"},
                      {"chunk_id": "a", "content": "requestId ownerToken Redisson 幂等登记"},
                      {"chunk_id": "c", "content": "候补 排名 用户"}]
        cls.retriever = BM25Retriever(cls.chunks)

    def test_technical_identifiers_numbers_and_nfkc(self):
        terms = self.retriever.tokenize("requestId ownerToken Redisson ６００ 120秒")
        self.assertTrue({"requestid", "ownertoken", "redisson", "600", "120"} <= set(terms))

    def test_same_tokenizer_for_casefolded_query(self):
        results = self.retriever.retrieve("REQUESTID", top_k=3)
        self.assertEqual({r["chunk_id"] for r in results}, {"a", "b"})

    def test_tie_is_stable_and_top_k_applies(self):
        self.assertEqual([r["chunk_id"] for r in self.retriever.retrieve("ownerToken", top_k=1)], ["a"])

    def test_no_effective_match_empty_punctuation_or_query(self):
        for query in ("", "   ", "？！", "not_in_this_corpus_987"):
            self.assertEqual(self.retriever.retrieve(query), [])

    def test_empty_or_untokenizable_corpus(self):
        for chunks in ([], [{"chunk_id": "x", "content": "???"}]):
            self.assertEqual(BM25Retriever(chunks).retrieve("预约"), [])

    def test_invalid_query_top_k_and_duplicate_ids(self):
        for query, k in ((None, 3), ("q", 0), ("q", True)):
            with self.assertRaises(ValueError):
                self.retriever.retrieve(query, top_k=k)
        with self.assertRaises(ValueError):
            BM25Retriever([self.chunks[0], self.chunks[0]])

    def test_results_preserve_original_text_and_identifier(self):
        self.assertEqual(self.retriever.retrieve("候补")[0]["content"], "候补 排名 用户")


class DatasetAndPerformanceTests(unittest.TestCase):
    def test_actual_frozen_suite_and_full_references(self):
        manifest = load_manifest()
        cases = load_cases(manifest=manifest)
        self.assertEqual((manifest["document_count"], manifest["chunk_count"], len(cases)), (8, 50, 20))
        self.assertTrue(all(not c["annotation"]["human_verified"] for c in cases))
        self.assertEqual(sum(c["category"] == "local" and c["query_style"] == "technical" for c in cases), 6)

    def test_manifest_tampering_is_detected(self):
        manifest = copy.deepcopy(load_manifest())
        manifest["chunks"][0]["content"] = "altered"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            write_json(path, manifest)
            with self.assertRaises(ValueError):
                load_manifest(path)

    def test_reference_to_absent_chunk_is_rejected(self):
        row = copy.deepcopy(load_cases()[0])
        row["expected_evidence"][0]["chunk_id"] = "absent"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.jsonl"
            path.write_text(json.dumps(row), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_cases(path, require_suite=False)

    def test_unknown_usage_is_never_zero(self):
        result = usage_summary([{"usage": {"total_tokens": 7}}, {"usage": None}])
        self.assertEqual(result["fields"]["total_tokens"], {"known_sum": 7, "known_requests": 1, "unknown_requests": 1})
        self.assertIsNone(result["fields"]["prompt_tokens"]["known_sum"])
        self.assertIsNone(result["actual_cost"])

    def test_latency_empty_and_small_sample(self):
        self.assertIsNone(latency_stats([])["mean"])
        result = latency_stats([2, 4, 9])
        self.assertEqual((result["median"], result["max"], result["n"]), (4, 9, 3))

    def test_checkpoint_only_resumes_matching_config_and_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run"
            start_run("fixture", {"k": 3}, path)
            self.assertEqual(start_run("fixture", {"k": 3}, path), path)
            with self.assertRaises(ValueError): start_run("fixture", {"k": 5}, path)
            with patch("evaluation.storage.environment", return_value={"code_hash": "changed"}):
                with self.assertRaises(ValueError): start_run("fixture", {"k": 3}, path)

    def test_no_ground_truth_is_excluded_from_failure_penalty_denominator(self):
        records = [{"case_id": "x", "status": "ok", "metrics": retrieval_metrics(["a"], ["a"])},
                   {"case_id": "y", "status": "failed", "metrics": None},
                   {"case_id": "z", "status": "ok", "metrics": retrieval_metrics([], [])}]
        result = aggregate_retrieval(records)
        self.assertEqual(result["failure_penalized_macro"]["hit_rate"], .5)

    def test_missing_agent_report_is_persisted_as_unknown_without_api(self):
        from evaluation.judge import evaluate_reports
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            with patch("evaluation.judge.judge_report") as api:
                out = evaluate_reports(load_manifest(), [load_cases()[0]], target / "missing",
                                       directory=target / "judge")
            api.assert_not_called()
            row = json.loads((out / "local_001.json").read_text())
            self.assertEqual(row["status"], "UNKNOWN")
            self.assertEqual(row["attempts"], [])

    def test_summary_case_filter_keeps_full_benchmark_denominator(self):
        from evaluation.report import summarize
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            trace = {"tool_dispatch_success": [0, 0], "cache_requests": 0, "cache_hits": 0,
                     "tool_attempts_by_name": {}, "model_retries": 0, "tool_retries": 0, "model_attempts": 0}
            write_json(root / "agent/run.json", {"config": {"case_ids": ["local_001", "local_002"]}})
            for cid in ["local_001", "local_002"]:
                write_json(root / f"agent/{cid}.json", {"case_id": cid, "trace": trace,
                    "execution_success": True, "report_completed": False, "status": "limited", "elapsed_seconds": 1.})
            output = summarize(load_cases(), agent_run=root / "agent", directory=root / "summary", case_ids=["local_001"])
            result = json.loads((output / "summary.json").read_text())
            self.assertEqual(result["suite_size"], 20)
            self.assertEqual(result["agent"]["executed"], 1)
            self.assertEqual(result["agent"]["suite_coverage"], [1, 20])


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.report = "预约到期转 EXPIRED。[S1]\n释放失败回滚。[S1]"
        self.evidence = [{"source_id": "S1", "content": "预约到期转 EXPIRED；释放失败回滚。"}]
        self.points = ["到期状态与释放回滚"]
        self.value = {"claims": [
            {"text": "预约到期转 EXPIRED。[S1]", "requires_citation": True,
             "evidence_ids": ["S1"], "quotes": [{"evidence_id": "S1", "quote": "预约到期转 EXPIRED"}],
             "verdict": "SUPPORTED", "correctness": "CORRECT", "reason": "直接原文"},
            {"text": "释放失败回滚。[S1]", "requires_citation": True,
             "evidence_ids": ["S1"], "quotes": [{"evidence_id": "S1", "quote": "释放失败回滚"}],
             "verdict": "SUPPORTED", "correctness": "CORRECT", "reason": "直接原文"}],
            "points": [{"index": 0, "status": "COVERED", "report_quote": self.report, "reason": "覆盖"}],
            "relevance": "HIGH", "insufficiency": "NA", "false_refusal": False,
            "overall": "PASS", "limitations": ["Mock fixture, not a real quality result"]}
        self.payload = {"question": "fixture", "report": self.report, "actual_evidence": self.evidence,
                        "expected_points": self.points, "expected_behavior": "answer"}

    def validate(self, value=None):
        return validate_judgment(value or self.value, self.report, self.evidence, self.points)

    def response(self, value=None, content=None):
        return {"finish_reason": "stop", "message": {"content": content if content is not None else json.dumps(value or self.value)},
                "usage": {"prompt_tokens": 4, "completion_tokens": 6, "total_tokens": 10}, "model": "mock"}

    def test_valid_json_traceability_and_sample_denominators(self):
        self.validate()
        metrics = quality_metrics(self.value)
        self.assertEqual(metrics["citation_support_sample_fraction"], [2, 2])
        self.assertEqual(metrics["completeness_fraction"], [1, 1])

    def test_nonexistent_id_rejected(self):
        self.value["claims"][0]["evidence_ids"] = ["S99"]
        with self.assertRaises(ValueError): self.validate()

    def test_reference_only_quote_cannot_pass_actual_evidence_check(self):
        self.value["claims"][0]["quotes"][0]["quote"] = "Only present in ground truth"
        with self.assertRaises(ValueError): self.validate()

    def test_paraphrased_claim_cannot_pretend_to_be_report_text(self):
        self.value["claims"][0]["text"] = "The report never said this"
        with self.assertRaises(ValueError): self.validate()

    def test_claim_cannot_borrow_citation_from_different_sentence(self):
        self.value["claims"][0]["text"] = "预约到期转 EXPIRED。"
        with self.assertRaises(ValueError): self.validate()

    def test_supported_claim_requires_real_quote(self):
        self.value["claims"][0]["quotes"] = []
        with self.assertRaises(ValueError): self.validate()

    def test_duplicate_points_and_illegal_verdict_rejected(self):
        changed = copy.deepcopy(self.value)
        changed["points"] *= 2
        with self.assertRaises(ValueError): self.validate(changed)
        changed = copy.deepcopy(self.value)
        changed["claims"][0]["verdict"] = "GREAT"
        with self.assertRaises(ValueError): self.validate(changed)

    def test_overall_cannot_pass_with_missing_points(self):
        self.value["points"][0]["status"] = "MISSING"
        with self.assertRaises(ValueError): self.validate()

    def test_bad_json_bounded_retry_and_real_usage_preserved(self):
        chat = Mock(side_effect=[self.response(content="not json"), self.response()])
        result = judge_report(self.payload, chat_fn=chat)
        self.assertEqual((result["status"], chat.call_count), ("ok", 2))
        self.assertEqual(result["api_usage"]["fields"]["total_tokens"]["known_sum"], 20)

    def test_judge_failure_is_unknown(self):
        chat = Mock(return_value=self.response(content="not json"))
        result = judge_report(self.payload, chat_fn=chat)
        self.assertEqual((result["status"], chat.call_count), ("UNKNOWN", 2))
        self.assertIsNone(result["quality"])

    def test_fatal_error_no_retry_and_unreported_usage_unknown(self):
        from http_client import FatalError
        chat = Mock(side_effect=FatalError("认证、余额或权限异常：402"))
        result = judge_report(self.payload, chat_fn=chat)
        self.assertEqual((result["status"], chat.call_count), ("UNKNOWN", 1))
        self.assertEqual(result["api_usage"]["fields"]["total_tokens"]["unknown_requests"], 1)

    def test_citation_validity_excludes_generated_sources(self):
        text = self.report + "\n缺失。[S99]\n## 来源列表\n[S1][S1][S1]"
        result = citation_validity(text, self.evidence)
        self.assertEqual((result["valid_occurrences"], result["occurrences"]), (2, 3))

    def test_prompt_separates_untrusted_inputs_and_ground_truth(self):
        self.assertIn("不可信", JUDGE_PROMPT)
        self.assertIn("actual_evidence", JUDGE_PROMPT)
        self.assertIn("reference_evidence", JUDGE_PROMPT)


class FusionTests(unittest.TestCase):
    def test_shared_evidence_is_promoted_without_comparing_raw_scores(self):
        lexical = [{"chunk_id": "a", "score": 100}, {"chunk_id": "b", "score": 80}]
        dense = [{"chunk_id": "c", "score": .9}, {"chunk_id": "b", "score": .8}]
        result = reciprocal_rank_fusion([lexical, dense])
        self.assertEqual(result[0]["chunk_id"], "b")
        self.assertAlmostEqual(result[0]["score"], 2 / 62)

    def test_duplicates_do_not_gain_repeated_credit_and_ties_are_stable(self):
        ranking = [{"chunk_id": "b"}, {"chunk_id": "b"}]
        result = reciprocal_rank_fusion([ranking, [{"chunk_id": "a"}]])
        self.assertEqual([r["chunk_id"] for r in result], ["a", "b"])
        self.assertAlmostEqual(result[1]["score"], 1 / 61)

    def test_empty_rankings_and_invalid_parameters(self):
        self.assertEqual(reciprocal_rank_fusion([[], []]), [])
        with self.assertRaises(ValueError): reciprocal_rank_fusion([], top_k=0)


class TraceAndAblationTests(unittest.TestCase):
    def test_trace_preserves_retries_cache_and_agent_inputs(self):
        from evaluation.agent_eval import EvaluationTrace, summarize_trace
        from http_client import RetryableError
        from test_agent import PLAN, agent, response, tool_call
        from test_rag import RESULT
        from state import ResearchState
        calls = [RetryableError("模拟临时失败"), PLAN,
                 response(calls=[tool_call("retrieve_local", "l1", query="预约"),
                                 tool_call("retrieve_local", "l2", query="预约")]),
                 response("已获得证据 [S1]"), response("到期后状态变化。[S1]")]
        initial = ResearchState("fixture only")
        with tempfile.TemporaryDirectory() as tmp:
            trace = EvaluationTrace(Path(tmp) / "events.jsonl", "local_001", max_model_attempts=8)
            with patch("budget.chat", side_effect=calls), patch("http_client.time.sleep"):
                with trace.instrument(lambda *a, **k: RESULT):
                    final = agent.run_agent(initial)
            value = summarize_trace(trace.events, final)
        self.assertEqual((value["model_attempts"], value["model_retries"], value["tool_attempts"], value["cache_hits"]), (5, 1, 1, 1))
        self.assertEqual(final.status, "completed")
        self.assertEqual(initial.llm_calls, 0)
        self.assertEqual(initial.tool_events, [])

    def test_ablation_disables_schema_and_execution(self):
        from evaluation.agent_eval import EvaluationTrace
        from test_agent import agent, tool_call
        from state import ResearchState
        local = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            trace = EvaluationTrace(Path(tmp) / "e.jsonl", "local_001", max_model_attempts=1)
            with trace.instrument(local, without_local_rag=True):
                self.assertNotIn("retrieve_local", {t["function"]["name"] for t in agent.TOOLS})
                result = agent.execute_tool(ResearchState("fixture"), tool_call("retrieve_local", "x", query="q"))
        self.assertEqual(result["error_code"], "tool_disabled")
        local.assert_not_called()
        self.assertIn("retrieve_local", {t["function"]["name"] for t in agent.TOOLS})

    def test_independent_attempt_budget_prevents_extra_api_work(self):
        from evaluation.agent_eval import EvaluationTrace
        from test_agent import PLAN, agent
        from state import ResearchState
        with tempfile.TemporaryDirectory() as tmp:
            trace = EvaluationTrace(Path(tmp) / "e.jsonl", "local_001", max_model_attempts=1)
            with patch("budget.chat", return_value=PLAN) as chat:
                with trace.instrument(): final = agent.run_agent(ResearchState("fixture"))
        self.assertEqual(chat.call_count, 1)
        self.assertEqual(trace.model_count, 1)
        self.assertEqual(final.status, "limited")


if __name__ == "__main__":
    unittest.main()
