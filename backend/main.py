import base64

import redis
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from ai_client import detect_image_mime
from config import settings
from schemas import ErrorResponse, GenerateResponse, HealthResponse, TaskStatusResponse, TemplateInfo
from template_loader import list_templates
from worker import celery_app, generate_wiki_doc_task
from celery.result import AsyncResult

app = FastAPI(
    title="MediaWiki AI Auto-Doc API",
    description="AI 기반 미디어위키 자동 문서 생성 API",
)


@app.on_event("startup")
def validate_settings_on_startup():
    if not settings.has_valid_openrouter_key:
        print(
            "WARNING: OPENROUTER_API_KEY가 설정되지 않았습니다. "
            "/generate 호출 시 오류가 발생합니다."
        )


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    body = ErrorResponse(error=message, code=code)
    return JSONResponse(status_code=status_code, content=body.model_dump())


@app.get("/health", response_model=HealthResponse)
async def health_check():
    redis_status = "ok"
    try:
        client = redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2)
        client.ping()
    except redis.RedisError as exc:
        redis_status = f"error: {exc}"

    overall = "ok" if redis_status == "ok" else "degraded"
    return HealthResponse(
        status=overall,
        redis=redis_status,
        mock_mode=settings.is_mediawiki_mock,
    )


@app.get("/")
async def serve_test_ui():
    return FileResponse("static/test_index.html")


@app.get("/templates", response_model=list[TemplateInfo])
async def get_templates():
    return [TemplateInfo(name=t["name"], **{k: v for k, v in t.items() if k != "name"}) for t in list_templates()]


@app.post("/generate", response_model=GenerateResponse, responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def generate_document(
    text: str = Form(..., description="사용자가 입력한 문서 설명"),
    instruction: str = Form(None, description="문서 작성에 대한 추가 지시사항"),
    template_name: str = Form(..., description="적용할 미디어위키 틀 이름"),
    images: list[UploadFile] = File(default=[]),
):
    if not text.strip():
        return _error_response(400, "EMPTY_TEXT", "text는 비어 있을 수 없습니다.")
    if not template_name.strip():
        return _error_response(400, "EMPTY_TEMPLATE", "template_name은 비어 있을 수 없습니다.")

    try:
        settings.validate_openrouter_key()
    except ValueError as exc:
        return _error_response(503, "MISSING_API_KEY", str(exc))

    images_data: list[dict] = []
    valid_images = [img for img in images if img.filename]
    if len(valid_images) > settings.MAX_IMAGES:
        return _error_response(
            400,
            "TOO_MANY_IMAGES",
            f"이미지는 최대 {settings.MAX_IMAGES}개까지만 업로드할 수 있습니다.",
        )

    for img in valid_images:
        content = await img.read()
        if len(content) > settings.MAX_IMAGE_SIZE_BYTES:
            return _error_response(
                400,
                "IMAGE_TOO_LARGE",
                f"이미지 '{img.filename}' 크기가 {settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024)}MB를 초과합니다.",
            )
        images_data.append(
            {
                "mime": detect_image_mime(content, img.content_type),
                "base64": base64.b64encode(content).decode("utf-8"),
            }
        )

    try:
        task = generate_wiki_doc_task.delay(
            text=text,
            instruction=instruction,
            template_name=template_name,
            images=images_data,
        )
    except redis.RedisError as exc:
        return _error_response(503, "QUEUE_UNAVAILABLE", f"Celery 큐 연결 실패: {exc}")

    return GenerateResponse(task_id=task.id)


@app.get("/status/{task_id}", response_model=TaskStatusResponse, responses={404: {"model": ErrorResponse}})
async def get_task_status(task_id: str):
    task_result = AsyncResult(task_id, app=celery_app)

    if task_result.status == "PENDING" and task_result.result is None:
        # Celery는 존재하지 않는 task_id도 PENDING으로 반환할 수 있음
        backend = celery_app.backend
        if hasattr(backend, "get_task_meta"):
            meta = backend.get_task_meta(task_id)
            if meta.get("status") == "PENDING" and not meta.get("result") and meta.get("date_done") is None:
                pass

    response = TaskStatusResponse(task_id=task_id, status=task_result.status)

    if task_result.status == "PROGRESS":
        meta = task_result.info or {}
        if isinstance(meta, dict):
            response.message = meta.get("message")
    elif task_result.status == "SUCCESS":
        response.result = task_result.result
    elif task_result.status == "FAILURE":
        response.error = str(task_result.info)

    return response
