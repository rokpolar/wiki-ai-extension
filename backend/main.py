import base64
from contextlib import asynccontextmanager

import redis
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ai_client import detect_image_mime
from dcinside.errors import InvalidDcUrlError
from dcinside.url_validator import parse_dc_url
from config import settings
from schemas import (
    DcImportRequest,
    ErrorResponse,
    GenerateResponse,
    HealthResponse,
    TaskStatusResponse,
    TemplateInfo,
)
from template_service import list_templates_for_ui
from worker import celery_app, generate_wiki_doc_task, import_dcinside_task
from celery.result import AsyncResult
from task_status import build_task_status


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.has_valid_openrouter_key:
        print(
            "WARNING: OPENROUTER_API_KEY가 설정되지 않았습니다. "
            "/generate 호출 시 오류가 발생합니다."
        )
    yield


app = FastAPI(
    title="MediaWiki AI Auto-Doc API",
    description="AI 기반 미디어위키 자동 문서 생성 API",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory="static"), name="static")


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
    return [TemplateInfo(**t) for t in list_templates_for_ui()]


@app.get("/dcimport")
async def serve_dcimport_ui():
    return FileResponse("static/dcimport.html")


@app.post("/import/dcinside", response_model=GenerateResponse, responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def import_dcinside_post(body: DcImportRequest):
    try:
        parse_dc_url(body.url)
    except InvalidDcUrlError as exc:
        return _error_response(400, exc.code, str(exc))

    try:
        settings.validate_openrouter_key()
    except ValueError as exc:
        return _error_response(503, "MISSING_API_KEY", str(exc))

    try:
        task = import_dcinside_task.delay(
            url=body.url.strip(),
            instruction=body.instruction,
            page_title=body.page_title,
        )
    except redis.RedisError as exc:
        return _error_response(503, "QUEUE_UNAVAILABLE", f"Celery 큐 연결 실패: {exc}")

    return GenerateResponse(task_id=task.id)


@app.post("/generate", response_model=GenerateResponse, responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def generate_document(
    text: str = Form(..., description="사용자가 입력한 문서 설명"),
    instruction: str = Form(None, description="문서 작성에 대한 추가 지시사항"),
    template_name: str = Form(..., description="적용할 미디어위키 틀 이름"),
    page_title: str = Form(None, description="저장할 위키 문서 제목 (필수)"),
    images: list[UploadFile] = File(default=[]),
):
    if not text.strip():
        return _error_response(400, "EMPTY_TEXT", "text는 비어 있을 수 없습니다.")
    if not template_name.strip():
        return _error_response(400, "EMPTY_TEMPLATE", "template_name은 비어 있을 수 없습니다.")
    if not (page_title and page_title.strip()):
        return _error_response(400, "EMPTY_PAGE_TITLE", "page_title은 비어 있을 수 없습니다.")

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
            page_title=page_title.strip(),
            images=images_data,
        )
    except redis.RedisError as exc:
        return _error_response(503, "QUEUE_UNAVAILABLE", f"Celery 큐 연결 실패: {exc}")

    return GenerateResponse(task_id=task.id)


@app.get("/status/{task_id}", response_model=TaskStatusResponse, responses={404: {"model": ErrorResponse}})
async def get_task_status(task_id: str):
    task_result = AsyncResult(task_id, app=celery_app)
    return TaskStatusResponse(**build_task_status(task_id, task_result, celery_app))
