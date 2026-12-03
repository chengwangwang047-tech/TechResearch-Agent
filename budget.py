
from model_client import chat
from state import ResearchState


class BudgetExceeded(RuntimeError):
    pass


def call_llm(
    state: ResearchState,
    messages: list[dict],
    tools=None,
    max_calls: int = 8
) -> dict:

    if state.llm_calls >= max_calls:
        raise BudgetExceeded("LLM调用次数已耗尽")

    state.llm_calls += 1

    return chat(messages, tools=tools)
