from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    error: str
    code: str


class GenerateResponse(BaseModel):
    status: str = "queued"
    task_id: str
    message: str = "Task has been added to the queue."


class TaskLogEntry(BaseModel):
    ts: str = ""
    level: str = "info"
    message: str = ""
    step: str = ""


class TaskStatusResponse(BaseModel):
    task_id: str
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
    name: str
    description: str = ""
    required: list[str] = Field(default_factory=list)
    optional: list[str] = Field(default_factory=list)
    source: str = "local"
    has_template_data: bool = False


class HealthResponse(BaseModel):
    status: str
    redis: str
    mock_mode: bool


class DcImportRequest(BaseModel):
    url: str
    instruction: str | None = None
    page_title: str | None = None
