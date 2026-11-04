from pydantic import BaseModel, Field


class AdminLogEntry(BaseModel):
    """운영자 대시보드 로그 한 건 형식이다."""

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
    """운영자 로그 목록 페이지 응답 형식이다."""

    items: list[AdminLogEntry] = Field(default_factory=list)
    total: int = 0
    limit: int = 100
    offset: int = 0


class HealthResponse(BaseModel):
    """헬스 체크 엔드포인트 응답 형식이다."""

    status: str
    redis: str
