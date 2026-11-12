from pydantic import BaseModel, Field


class AdminLogEntry(BaseModel):
    """One log entry for the administrator dashboard."""

    id: str
    ts: str
    ts_unix: float | None = None
    level: str = "info"
    step: str = ""
    message: str = ""
    username: str | None = None
    task_id: str | None = None
    queue_id: str | None = None
    job_type: str | None = None
    source: str = "task"
    extra: dict = Field(default_factory=dict)


class AdminLogListResponse(BaseModel):
    """One page of administrator log entries."""

    items: list[AdminLogEntry] = Field(default_factory=list)
    total: int = 0
    limit: int = 100
    offset: int = 0


class HealthResponse(BaseModel):
    """Health endpoint response."""

    status: str
    redis: str
