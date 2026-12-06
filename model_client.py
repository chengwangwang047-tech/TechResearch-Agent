from config import BASE_URL, MODEL
from http_client import post_json


def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    *,
    deadline: float | None = None,
) -> dict:
    url = f"{BASE_URL}/chat/completions"
    body = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "thinking": {"type": "disabled"},
        "max_tokens": 3000,
    }

    if tools is not None:
        body["tools"] = tools

    data = post_json(url, body, timeout=60.0, deadline=deadline)

    return {
        "model": data.get("model", MODEL),
        "message": data["choices"][0]["message"],
        "finish_reason": data["choices"][0]["finish_reason"],
        "usage": data["usage"],
    }
