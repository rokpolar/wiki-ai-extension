from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    error: str
    code: str


class GenerateResponse(BaseModel):
    status: str = "queued"
    task_id: str
    message: str = "Task has been added to the queue."


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    message: str | None = None
    result: dict | None = None
    error: str | None = None


class TemplateInfo(BaseModel):
    name: str
    description: str = ""
    required: list[str] = Field(default_factory=list)
    optional: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    redis: str
    mock_mode: bool
