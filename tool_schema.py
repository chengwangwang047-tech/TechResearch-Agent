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