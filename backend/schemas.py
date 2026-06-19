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
    images: list[DraftImageInfo] = Field(default_factory=list)


class DcImportRequest(BaseModel):
    """디시인사이드 글 가져오기 요청 본문 형식이다."""

    url: str
    template_name: str | None = None
    instruction: str | None = None
    page_title: str | None = None
