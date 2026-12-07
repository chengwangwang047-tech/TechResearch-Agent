"""Refresh the learning snapshot from an explicit allowlist; never read local credentials."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ".env.example", ".gitignore", ".editorconfig", ".gitattributes", "Makefile", ".github/workflows/ci.yml",
    "requirements.txt", "compose.yaml", "state.py", "config.py", "http_client.py",
    "model_client.py", "budget.py", "planner.py", "tools.py", "tool_schema.py", "reporter.py", "agent.py",
    *[f"rag/{name}.py" for name in ["settings", "errors", "loader", "chunker", "embedding", "vector_store", "ingest", "retriever"]],
    *[f"service/{name}.py" for name in ["models", "store", "tasks", "api"]],
    "mcp_demo/server.py", "mcp_demo/client.py", "test_service.py", "scripts/validate_day7.py", "scripts/check_repository.py",
]


def main():
    parts = ["""# TechResearch Agent · Day 7 最终源码汇总

本文件从当前源码白名单直接生成，覆盖 Agent 主流程、可靠性、本地 Qdrant RAG、新增 HTTP 服务、独立 MCP Demo 与 Day 7 验证。只汇总代码，不读取 `.env`、模型缓存或数据库。

学习顺序：先读 [Day7 学习指南](../learning/Day7_Learning_Guide.md) 理解架构，再按状态模型 → SQLite → 任务管理 → HTTP/SSE → MCP 阅读。运行方法见 [README](../../README.md)，实际结果见 [开发与验收报告](../reports/Day7_Development_Acceptance_Report.md)。

Day 6 独立评测代码、冻结结果与结论仍见 [Day6 源码汇总](Day6_Source_Code_Overview.md) 及 `evaluation/`；Day 7 没有修改 BM25、RRF 或默认向量检索策略。原有测试仍在 `test_agent.py`、`test_reliability.py`、`test_rag.py`、`test_evaluation.py`。

更新命令：`.venv/bin/python scripts/build_day7_source.py`。

"""]
    for relative in FILES:
        path = ROOT / relative
        language = "python" if path.suffix == ".py" else "yaml" if path.suffix in {".yaml", ".yml"} else "makefile" if path.name == "Makefile" else "text"
        parts.append(f"## `{relative}`\n\n```{language}\n{path.read_text(encoding='utf-8').rstrip()}\n```\n\n")
    output = ROOT / "docs/source/TechResearch-Agent_Source.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(parts).rstrip() + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
