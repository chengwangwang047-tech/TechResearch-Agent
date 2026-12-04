from config import BASE_URL
from http_client import post_json


def search(
    query: str, limit: int = 5, *, deadline: float | None = None
) -> list[dict]:
    url = f"{BASE_URL}/v1/tools/search"
    body = {
        "query": query,
        "count": limit,
        "need_content": False,
    }
    data = post_json(url, body, timeout=30.0, deadline=deadline)

    return [
        {"title": item["title"], "url": item["url"], "snippet": item["snippet"]}
        for item in data["results"]
    ]


def fetch(page_url: str, *, deadline: float | None = None) -> dict:
    url = f"{BASE_URL}/v1/tools/fetch"
    data = post_json(url, {"url": page_url}, timeout=60.0, deadline=deadline)

    return {
        "title": data["title"],
        "url": page_url,
        "content": data["content"],
    }
