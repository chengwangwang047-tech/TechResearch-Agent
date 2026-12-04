import asyncio
import math
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from config import API_KEY


class RetryableError(RuntimeError):
    def __init__(self, message: str, *, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class FatalError(RuntimeError):
    pass


class TaskTimeout(RuntimeError):
    pass


def remaining_seconds(deadline: float | None) -> float | None:
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TaskTimeout("整体任务超时")
    return remaining


def wait_before_retry(error: RetryableError, deadline: float | None) -> None:
    remaining = remaining_seconds(deadline)
    delay = error.retry_after if error.retry_after is not None else 1.0
    if remaining is not None and delay >= remaining:
        raise TaskTimeout(f"整体任务剩余时间不足以等待重试：{error}") from error
    time.sleep(delay)


def retry_after_seconds(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip()
    try:
        if value.isascii() and value.isdecimal():
            seconds = float(value)
            return seconds if math.isfinite(seconds) else None
        until = parsedate_to_datetime(value)
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        return max(0.0, (until - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, OverflowError):
        return None


def require_sync_context() -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    raise RuntimeError("请通过 await asyncio.to_thread(...) 调用同步 Agent 或 HTTP 入口")


async def _post_json(
    url: str, body: dict, timeout: float, deadline: float | None
) -> dict:
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }
    scope = asyncio.timeout(remaining_seconds(deadline))
    try:
        async with scope:
            async with httpx.AsyncClient(timeout=timeout) as client:
                remaining_seconds(deadline)
                response = await client.post(url, headers=headers, json=body)
                response.raise_for_status()
                try:
                    data = response.json()
                except ValueError as e:
                    raise RuntimeError("JSON 解析失败") from e

                if not isinstance(data, dict):
                    raise RuntimeError("JSON 响应必须是对象")
                remaining_seconds(deadline)
                return data

    except TimeoutError as e:
        if scope.expired():
            raise TaskTimeout("整体任务超时") from e
        raise

    except httpx.TimeoutException as e:
        raise RetryableError("API 请求超时") from e

    except httpx.HTTPStatusError as e:
        status = e.response.status_code
        if status in (401, 402, 403):
            raise FatalError(f"认证、余额或权限异常：{status}") from e

        if status in (429, 500, 502, 503, 504):
            raise RetryableError(
                f"API 暂时不可用：{status}",
                retry_after=retry_after_seconds(e.response.headers.get("Retry-After")),
            ) from e

        raise RuntimeError(f"API 请求失败，状态码：{status}") from e

    except httpx.NetworkError as e:
        raise RetryableError("网络连接或读写失败") from e

    except httpx.RequestError as e:
        raise RuntimeError("网络请求失败") from e


def post_json(
    url: str, body: dict, timeout: float = 60.0, *, deadline: float | None = None
) -> dict:
    remaining_seconds(deadline)
    require_sync_context()
    return asyncio.run(_post_json(url, body, timeout, deadline))
