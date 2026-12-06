TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "根据关键词搜索互联网技术资料，返回标题、链接和摘要",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索关键词"
                    }
                },
                "required": ["query"],
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "fetch",
            "description": "根据网页URL读取正文，用于获取更详细的技术资料",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "需要读取的网页URL"
                    }
                },
                "required": ["url"],
                "additionalProperties": False
            }
        }
    }
]

TOOLS.append({
    "type": "function",
    "function": {
        "name": "retrieve_local",
        "description": "检索已入库的本地项目技术文档。私有业务实现优先使用此工具。只读，Python 控制 Top-K；空结果不代表项目没有该功能。",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 500,
                                     "description": "围绕具体业务机制的中文检索词；证据不足时改写查询"}},
            "required": ["query"], "additionalProperties": False
        }
    }
})
