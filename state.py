from dataclasses import dataclass, field


MAX_SEARCH_CALLS = 4
MAX_FETCH_CALLS = 6
MAX_LOCAL_CALLS = 4


@dataclass
class ResearchState:
    question: str
    plan: list[str] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    allowed_urls: set[str] = field(default_factory=set)
    rounds: int = 0
    llm_calls: int = 0
    search_calls: int = 0
    fetch_calls: int = 0
    local_calls: int = 0
    local_cache: dict = field(default_factory=dict)
    rag_metrics: list[dict] = field(default_factory=list)
    usage_records: list[dict] = field(default_factory=list)
    tool_events: list[dict] = field(default_factory=list)
    max_rounds: int = 3
    max_model_calls: int = 8
    max_tool_calls: int = 10
    report: str = ""
    status: str = "running"
    need_more: bool = True
    research_result: str = ""

    max_seconds: float = 180.0
    deadline: float | None = None
    stalled_rounds: int = 0
