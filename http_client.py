
import httpx
from config import API_KEY


def post_json(url: str, body: dict, timeout: float = 60.0) -> dict:
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json"
    }

    try:
        response = httpx.post(
            url,
            headers=headers,
            json=body,
            timeout=timeout
        )

        response.raise_for_status()
        return response.json()

    except httpx.TimeoutException as e:
        raise RuntimeError("API 请求超时") from e

    except httpx.HTTPStatusError as e:
        status = e.response.status_code
        raise RuntimeError(f"API 请求失败，状态码：{status}") from e

    except httpx.RequestError as e:
        raise RuntimeError("网络请求失败") from e

    except ValueError as e:
        raise RuntimeError("JSON 解析失败") from e
