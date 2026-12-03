from http_client import post_json
import httpx
from config import API_KEY, BASE_URL


def search(query: str, limit: int = 5) -> list[dict]:
    url = f"{BASE_URL}/v1/tools/search"

    

    body = {
        "query": query,
        "count": limit,
        "need_content": False
    }

    

    data = post_json(url, body, timeout=30.0)

    results = []

    for item in data["results"]:
        results.append({
            "title": item["title"],
            "url": item["url"],
            "snippet": item["snippet"]
        })

    return results

def fetch(page_url: str) -> dict:
    url = f"{BASE_URL}/v1/tools/fetch"


    body = {
        "url": page_url
    }

    data = post_json(url, body, timeout=60.0)

    return {
        "title": data["title"],
        "url": page_url,
        "content": data["content"]
    }
