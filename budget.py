from model_client import chat
from state import ResearchState


class BudgetExceeded(RuntimeError):
    pass


def call_llm(
    state: ResearchState,
    messages: list[dict],
    tools=None,
    max_calls: int | None = None
) -> dict:
    limit = state.max_model_calls
    if max_calls is not None:
        limit = min(limit, max_calls)
    if state.llm_calls >= limit:
        raise BudgetExceeded("LLM调用次数已耗尽")

    state.llm_calls += 1
    return chat(messages, tools=tools)
