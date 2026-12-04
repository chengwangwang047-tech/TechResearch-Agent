from http_client import RetryableError, remaining_seconds, wait_before_retry
from model_client import chat
from state import ResearchState


class BudgetExceeded(RuntimeError):
    pass


def call_llm(
    state: ResearchState,
    messages: list[dict],
    tools=None,
    max_calls: int | None = None,
) -> dict:
    limit = state.max_model_calls
    if max_calls is not None:
        limit = min(limit, max_calls)

    for attempt in range(2):
        remaining_seconds(state.deadline)
        if state.llm_calls >= limit:
            raise BudgetExceeded("LLM调用次数已耗尽")

        state.llm_calls += 1
        try:
            return chat(messages, tools=tools, deadline=state.deadline)

        except RetryableError as e:
            remaining_seconds(state.deadline)
            if attempt == 1:
                raise

            if state.llm_calls >= limit:
                raise BudgetExceeded(f"LLM重试预算不足：{e}") from e

            wait_before_retry(e, state.deadline)
