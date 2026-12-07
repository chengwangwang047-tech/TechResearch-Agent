from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    question: str = Field(min_length=1, max_length=2000)
    max_seconds: float = Field(default=180.0, gt=0, le=180, allow_inf_nan=False)
    max_model_calls: int = Field(default=8, ge=1, le=8)
    max_tool_calls: int = Field(default=10, ge=0, le=10)
    max_rounds: int = Field(default=3, ge=0, le=3)


class TaskView(BaseModel):
    task_id: UUID
    question: str
    status: Literal["queued", "running", "succeeded", "failed"]
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    agent_status: str | None = None
    error_code: str | None = None
    error: str | None = None


class ReportView(TaskView):
    report: str | None = None
