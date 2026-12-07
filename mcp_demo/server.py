import asyncio
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from rag.errors import RagError
from rag.retriever import retrieve_local as local_retrieve

mcp = FastMCP("TechResearch Local Retrieval")


@mcp.tool(structured_output=True)
async def retrieve_local(query: Annotated[str, Field(min_length=1, max_length=500)]) -> dict[str, Any]:
    """检索现有 Qdrant 本地知识库，返回真实片段、来源与检索指标。"""
    try:
        return await asyncio.to_thread(local_retrieve, query)
    except RagError as exc:
        return {"error": str(exc), "error_code": exc.code}


if __name__ == "__main__":
    mcp.run(transport="stdio")
