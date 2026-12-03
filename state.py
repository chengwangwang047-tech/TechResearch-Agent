
from dataclasses import dataclass, field


@dataclass
class ResearchState:
    question: str
    plan: list[str] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)

    rounds: int = 0
    llm_calls: int = 0
    search_calls: int = 0
    fetch_calls: int = 0

    report: str = ""
    status: str = "running"
    need_more: bool = True
