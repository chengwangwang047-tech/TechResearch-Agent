import argparse
import asyncio
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run(query):
    # The SDK inherits only a safe environment subset; explicitly forward retrieval settings.
    environment = {key: os.environ[key] for key in (
        "HF_HUB_OFFLINE", "RAG_MODE", "RAG_MODEL", "RAG_CACHE_DIR", "RAG_TOP_K", "RAG_SCORE_THRESHOLD",
        "QDRANT_URL", "QDRANT_PATH", "QDRANT_COLLECTION",
    ) if key in os.environ}
    parameters = StdioServerParameters(command=sys.executable, args=["-m", "mcp_demo.server"],
                                       cwd=str(Path(__file__).resolve().parents[1]), env=environment)
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print(json.dumps({"tools": [tool.model_dump(mode="json") for tool in tools.tools]}, ensure_ascii=False))
            result = await session.call_tool("retrieve_local", {"query": query}, read_timeout_seconds=timedelta(seconds=45))
            print(result.model_dump_json(indent=2))
            if result.isError or (result.structuredContent or {}).get("error_code"):
                raise RuntimeError("MCP 工具调用失败，详见返回的 error_code")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Discover and call retrieve_local via MCP stdio")
    parser.add_argument("query", nargs="?", default="ResQ requestId 幂等如何处理重复预约请求？")
    asyncio.run(run(parser.parse_args().query))
