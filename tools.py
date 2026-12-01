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


if __name__ == "__main__":
    results = search(
        "Redisson lock watchdog site:redisson.pro",
        3
    )

    for i, item in enumerate(results, start=1):
        print(f"{i}. {item['title']}")
        print(item["url"])

    if results:
        page = fetch(results[0]["url"])

        print("\n===== 网页读取结果 =====")
        print("标题：", page["title"])
        print("来源：", page["url"])
        print("正文字符数：", len(page["content"]))
        print(page["content"][:2000])
    else:
        print("没有找到搜索结果")
