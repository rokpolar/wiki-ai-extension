from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """API 오류 응답 본문 형식이다."""

    error: str
    code: str


class GenerateResponse(BaseModel):
    """작업 큐 등록 성공 응답 형식이다."""

    status: str = "queued"
    task_id: str
    queue_id: str | None = None
    message: str = "Task has been added to the queue."


class AdminQueueJobInfo(BaseModel):
    """운영자용 대기열 작업 상세 정보 형식이다."""

    queue_id: str
    job_type: str
    username: str | None = None
    status: str
    task_id: str | None = None
    error: str | None = None
    created_at: float | None = None
    updated_at: float | None = None
    user_retry_count: int = 0
    payload: dict = Field(default_factory=dict)
    image_count: int = 0
    text_length: int = 0
    page_title: str | None = None
    result_page_title: str | None = None
    result_url: str | None = None
    models_used: list[str] = Field(default_factory=list)


class AdminDailyStats(BaseModel):
    """일별 OpenRouter 호출 통계 한 행 형식이다."""

    date: str
    calls: int = 0
    success: int = 0
    error: int = 0
    rate_limit: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    by_model: dict[str, int] = Field(default_factory=dict)


class AdminTodayStats(BaseModel):
    """당일 OpenRouter 호출 요약 형식이다."""

    date: str
    calls: int = 0
    success: int = 0
    error: int = 0
    rate_limit: int = 0
    by_model: dict[str, int] = Field(default_factory=dict)


class AdminDashboardStats(BaseModel):
    """운영자 대시보드 OpenRouter 통계 응답 형식이다."""

    today: AdminTodayStats
    daily: list[AdminDailyStats] = Field(default_factory=list)
    bot_ingest: dict = Field(default_factory=dict)


class BotDraftListItem(BaseModel):
    draft_id: str
    seed_id: str = ""
    page_title: str = ""
    template_name: str = ""
    source_url: str = ""
    status: str = ""
    coverage_pct: float = 0
    created_at: float | None = None
    updated_at: float | None = None


class BotDraftDetail(BotDraftListItem):
    fields: dict = Field(default_factory=dict)
    body_wikitext: str = ""
    source_text_preview: str = ""
    coverage: dict = Field(default_factory=dict)
    published_url: str = ""
    reject_reason: str = ""


class BotDraftRejectRequest(BaseModel):
    reason: str = ""


class BotIngestStatus(BaseModel):
    daily_limit: int = 600
    calls_today: int = 0
    remaining: int = 600
    success: int = 0
    error: int = 0
    skips: dict = Field(default_factory=dict)
    circuits: dict = Field(default_factory=dict)
    drafts: dict = Field(default_factory=dict)
    seeds: dict = Field(default_factory=dict)
    bulk_mode: bool = False


class AdminJobRecord(AdminQueueJobInfo):
    """운영자 대시보드 작업 기록 한 건 형식이다."""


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


class AdminJobListResponse(BaseModel):
    """운영자 작업 목록 페이지 응답 형식이다."""

    items: list[AdminJobRecord] = Field(default_factory=list)
    total: int = 0
    limit: int = 100
    offset: int = 0


class QueueJobInfo(BaseModel):
    """사용자 대기열 작업 한 건의 공개 정보 형식이다."""

    queue_id: str
    job_type: str
    status: str
    task_id: str | None = None
    error: str | None = None
    created_at: float | None = None
    updated_at: float | None = None
    user_retry_count: int = 0
    payload_preview: dict = Field(default_factory=dict)
    image_count: int = 0
    text_length: int = 0


class TaskLogEntry(BaseModel):
    """작업 진행 로그 한 줄 형식이다."""

    ts: str = ""
    level: str = "info"
    message: str = ""
    step: str = ""


class TaskStatusResponse(BaseModel):
    """Celery 작업 상태·로그·결과 조회 응답 형식이다."""

    task_id: str
    queue_id: str | None = None
    status: str
    message: str | None = None
    step: str | None = None
    level: str = "info"
    logs: list[TaskLogEntry] = Field(default_factory=list)
    retry_count: int | None = None
    max_retries: int | None = None
    last_error: str | None = None
    error: str | None = None
    result: dict | None = None


class TemplateInfo(BaseModel):
    """위키 템플릿 메타데이터 한 항목 형식이다."""

    name: str
    description: str = ""
    required: list[str] = Field(default_factory=list)
    optional: list[str] = Field(default_factory=list)
    source: str = "wiki"
    has_template_data: bool = False


class HealthResponse(BaseModel):
    """헬스 체크 엔드포인트 응답 형식이다."""

    status: str
    redis: str
    mock_mode: bool
    write_mode: str = "draft"


class DraftImageInfo(BaseModel):
    """임시저장 이미지 메타데이터 한 항목 형식이다."""

    image_id: str
    filename: str
    mime: str
    role: str
    size: int = 0


class DraftListItem(BaseModel):
    """임시저장 목록 항목 형식이다."""

    draft_id: str
    draft_type: str = "generate"
    label: str
    page_title: str = ""
    template_name: str = ""
    image_count: int = 0
    created_at: float | None = None
    updated_at: float | None = None
    username: str | None = None


class DraftDetail(DraftListItem):
    """임시저장 상세 정보 형식이다."""

    template_custom: str = ""
    text: str = ""
    instruction: str = ""
    images: list[DraftImageInfo] = Field(default_factory=list)


class DcImportRequest(BaseModel):
    """디시인사이드 글 가져오기 요청 본문 형식이다."""

    url: str
    template_name: str | None = None
    instruction: str | None = None
    page_title: str | None = None
