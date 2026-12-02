from http_client import post_json
import httpx
from config import API_KEY, BASE_URL, MODEL


def chat(messages: list[dict],
         tools: list[dict] | None = None) -> dict:
    url = f"{BASE_URL}/chat/completions"

    body = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "thinking": {"type": "disabled"},
        "max_tokens": 3000
    }

    if tools is not None:
        body["tools"] = tools

    data = post_json(url, body, timeout=60.0)

    return {
    "message": data["choices"][0]["message"],
    "finish_reason": data["choices"][0]["finish_reason"],
    "usage": data["usage"]
}

if __name__ == "__main__":
    tools = [
        {
            "type": "function",
            "function": {
                "name": "search",
                "description": "搜索互联网中的技术资料",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "搜索关键词"
                        }
                    },
                    "required": ["query"]
                }
            }
        }
    ]

    messages = [
        {
            "role": "system",
            "content": "你是一个技术调研助手，回答问题前必须先使用搜索工具查找资料。"
        },
        {
            "role": "user",
            "content": "Redisson看门狗机制是如何实现的？"
        }
    ]

    result = chat(messages, tools)

    print(result["message"])
    print(result["usage"])
