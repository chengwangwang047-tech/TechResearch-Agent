"""python -m evaluation.runner --help; paid API work is always an explicit subcommand."""
import argparse
import json
from pathlib import Path

from evaluation.dataset import DEFAULT_CASES, DEFAULT_MANIFEST, load_cases, load_manifest, select_cases


def main():
    parser = argparse.ArgumentParser(description="Day 6 reproducible evaluation")
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("freeze", help="Freeze current corpus; never overwrite an existing version")
    freeze.add_argument("--output", type=Path, default=DEFAULT_MANIFEST)
    for name in ("retrieval", "agent", "judge", "summary"):
        sub = commands.add_parser(name)
        sub.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
        sub.add_argument("--dataset", type=Path, default=DEFAULT_CASES)
        sub.add_argument("--case-id", nargs="+")
        sub.add_argument("--run-dir", type=Path)
        if name == "retrieval":
            sub.add_argument("--methods", nargs="+", choices=["bm25", "vector", "rrf"], default=["bm25", "vector"])
            sub.add_argument("--ks", nargs="+", type=int, default=[3])
        if name == "agent":
            sub.add_argument("--max-cases", type=int, default=3)
            sub.add_argument("--timeout", type=float, default=240.)
            sub.add_argument("--max-rounds", type=int, default=5)
            sub.add_argument("--max-model-calls", type=int, default=10)
            sub.add_argument("--max-tool-calls", type=int, default=10)
            sub.add_argument("--max-total-model-attempts", type=int, default=30)
            sub.add_argument("--without-local-rag", action="store_true")
        if name == "judge":
            sub.add_argument("--agent-run", type=Path, required=True)
            sub.add_argument("--timeout", type=float, default=120.)
            sub.add_argument("--max-attempts", type=int, default=2)
            sub.add_argument("--max-total-model-attempts", type=int, default=6)
        if name == "summary":
            sub.add_argument("--retrieval-run", type=Path)
            sub.add_argument("--agent-run", type=Path)
            sub.add_argument("--judge-run", type=Path)
    args = parser.parse_args()
    if args.command == "freeze":
        from evaluation.dataset import freeze_corpus
        manifest = freeze_corpus(args.output)
        print(json.dumps({k: manifest[k] for k in ("manifest_hash", "document_count", "chunk_count")}, ensure_ascii=False))
        return
    manifest = load_manifest(args.manifest)
    cases = load_cases(args.dataset, manifest)
    selected = select_cases(cases, args.case_id, "local" if args.command == "retrieval" else None)
    if not selected:
        parser.error("No cases selected")
    if args.command == "retrieval":
        if any(not 1 <= k <= 20 for k in args.ks) or len(set(args.ks)) != len(args.ks):
            parser.error("K must be unique integers in [1,20]")
        from evaluation.retrieval_eval import evaluate_retrieval
        path, summary = evaluate_retrieval(manifest, selected, methods=args.methods, ks=args.ks, directory=args.run_dir)
        print(json.dumps({"run_dir": str(path), "summary": {k: {n: v for n, v in s.items()
              if n not in {"by_style", "per_case_basis"}} for k, s in summary.items()}}, ensure_ascii=False, indent=2))
    elif args.command == "agent":
        if len(selected) > args.max_cases:
            parser.error("Select cases or explicitly raise --max-cases; default API limit is 3 cases")
        if min(args.timeout, args.max_rounds, args.max_model_calls, args.max_tool_calls,
               args.max_total_model_attempts) <= 0:
            parser.error("Budgets must be positive")
        from evaluation.agent_eval import evaluate_agent
        print(evaluate_agent(manifest, selected, directory=args.run_dir, timeout=args.timeout,
            max_rounds=args.max_rounds, max_model_calls=args.max_model_calls, max_tool_calls=args.max_tool_calls,
            max_total_model_attempts=args.max_total_model_attempts, without_local_rag=args.without_local_rag))
    elif args.command == "judge":
        from evaluation.judge import evaluate_reports
        print(evaluate_reports(manifest, selected, args.agent_run, directory=args.run_dir,
            timeout=args.timeout, max_attempts=args.max_attempts, max_total_model_attempts=args.max_total_model_attempts))
    elif args.command == "summary":
        from evaluation.report import summarize
        print(summarize(cases, retrieval_run=args.retrieval_run, agent_run=args.agent_run,
                        judge_run=args.judge_run, directory=args.run_dir, case_ids=args.case_id))


if __name__ == "__main__":
    main()
