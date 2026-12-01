from http_client import post_json
import httpx
from config import API_KEY, BASE_URL, MODEL


def chat(messages: list[dict]) -> dict:
    url = f"{BASE_URL}/chat/completions"

    body = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "thinking": {"type": "disabled"},
        "max_tokens": 1000
    }


    data = post_json(url, body, timeout=60.0)

    return {
        "content": data["choices"][0]["message"]["content"],
        "usage": data["usage"]
    }

if __name__ == "__main__":
    messages = [
        {
            "role": "system",
            "content": "你是一个技术调研助手，请简洁回答问题。"
        },
        {
            "role": "user",
            "content": "Redis分布式锁为什么需要设置过期时间？"
        }
    ]

    result = chat(messages)

    print(result["content"])
    print(result["usage"])
