from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Optional

import redis
from celery.result import AsyncResult
from fastapi import Cookie, Depends, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from auth import (
    bootstrap_session_from_wiki_cookies,
    clear_session_cookie,
    create_session,
    delete_session,
    get_session,
    is_queue_admin,
    require_queue_admin,
    require_session,
    resolve_session_id,
    set_session_cookie,
    wiki_clientlogin,
)
from config import settings
from drafts import (
    delete_draft,
    draft_detail,
    get_draft_for_session,
    get_image_file,
    list_drafts_for_session,
    save_generate_draft,
)
from dcinside.errors import InvalidDcUrlError
from dcinside.url_validator import parse_dc_url
from job_queue import (
    admin_job_view,
    build_task_payload,
    celery_kwargs,
    create_job,
    delete_job,
    get_job,
    link_task,
    list_failed_jobs,
    mark_requeued,
)
from mediawiki_client import list_page_titles
from schemas import (
    AdminQueueJobInfo,
    DcImportRequest,
    DraftDetail,
    DraftListItem,
    ErrorResponse,
    GenerateResponse,
    HealthResponse,
    TaskStatusResponse,
    TemplateInfo,
)
from task_status import build_task_status
from template_service import list_templates_for_ui
from uploads import (
    read_draft_representative_image,
    read_draft_uploaded_images,
    read_representative_image,
    read_uploaded_images,
)
from worker import (
    append_to_page_task,
    celery_app,
    generate_wiki_doc_task,
    import_dcinside_task,
)

TASK_BY_TYPE = {
    "generate": generate_wiki_doc_task,
    "append": append_to_page_task,
    "dcimport": import_dcinside_task,
}

_STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작·종료 시 OpenRouter API 키 설정을 점검한다."""
    if not settings.has_valid_openrouter_key:
        print(
            "WARNING: OPENROUTER_API_KEY가 설정되지 않았습니다. "
            "/generate 호출 시 오류가 발생합니다."
        )
    yield


app = FastAPI(
    title="Wiki AI Extension API",
    description="AI 기반 미디어위키 자동 문서 생성 API",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory="static"), name="static")


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    """에러 코드와 메시지로 JSON 오류 응답을 만든다."""
    return JSONResponse(status_code=status_code, content=ErrorResponse(error=message, code=code).model_dump())


def _serve_html(filename: str) -> HTMLResponse:
    """정적 HTML 파일을 읽어 베이스 경로를 치환해 반환한다."""
    content = (_STATIC_DIR / filename).read_text(encoding="utf-8")
    base = settings.ai_extension_base_path
    return HTMLResponse(content.replace("{{AI_EXTENSION_BASE}}", base).replace("{{WIKI_AI_EXTENSION_BASE}}", base))


def _require_openrouter():
    """OpenRouter API 키가 없으면 503 오류 응답을 반환한다."""
    try:
        settings.validate_openrouter_key()
    except ValueError as exc:
        return _error_response(503, "MISSING_API_KEY", str(exc))
    return None


def _enqueue(session: dict, job_type: str, task_fn: Callable, **fields):
    """세션 정보로 큐 작업을 만들고 Celery 태스크를 등록한다."""
    payload = build_task_payload(job_type=job_type, session=session, **fields)
    queue_id = create_job(username=session["username"], job_type=job_type, payload=payload)
    task = task_fn.delay(**celery_kwargs(payload))
    link_task(queue_id, task.id)
    return queue_id, task.id


def _dispatch(session: dict, job_type: str, **fields):
    """OpenRouter 검증 후 작업 유형별 Celery 작업을 큐에 넣는다."""
    if err := _require_openrouter():
        return err
    try:
        queue_id, task_id = _enqueue(session, job_type, TASK_BY_TYPE[job_type], **fields)
    except redis.RedisError as exc:
        return _error_response(503, "QUEUE_UNAVAILABLE", f"Celery 큐 연결 실패: {exc}")
    return GenerateResponse(task_id=task_id, queue_id=queue_id)


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Redis 연결과 서비스 상태를 확인하는 헬스 체크 엔드포인트이다."""
    try:
        redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2).ping()
        redis_status = "ok"
    except redis.RedisError as exc:
        redis_status = f"error: {exc}"
    return HealthResponse(
        status="ok" if redis_status == "ok" else "degraded",
        redis=redis_status,
        mock_mode=settings.is_mediawiki_mock,
        write_mode="user",
    )


@app.get("/login")
async def serve_login():
    """로그인 페이지 HTML을 제공한다."""
    return _serve_html("login.html")


@app.post("/auth/login")
async def auth_login(response: Response, username: str = Form(...), password: str = Form(...)):
    """위키 계정으로 로그인하고 세션 쿠키를 발급한다."""
    try:
        wiki_username, wiki_cookies = wiki_clientlogin(username, password)
    except ValueError as exc:
        return JSONResponse(status_code=401, content={"detail": str(exc)})
    except Exception as exc:
        return JSONResponse(status_code=503, content={"detail": f"위키 서버 오류: {exc}"})

    set_session_cookie(response, create_session(wiki_username, wiki_cookies))
    return {"username": wiki_username}


@app.post("/auth/logout")
async def auth_logout(
    response: Response,
    ai_extension_session: Optional[str] = Cookie(default=None, alias="ai_extension_session"),
    wiki_ai_extension_session: Optional[str] = Cookie(default=None, alias="wiki_ai_extension_session"),
):
    """세션을 삭제하고 로그인 쿠키를 지운다."""
    if sid := resolve_session_id(ai_extension_session, wiki_ai_extension_session):
        delete_session(sid)
    clear_session_cookie(response)
    return {"ok": True}


@app.get("/auth/me")
async def auth_me(
    request: Request,
    response: Response,
    ai_extension_session: Optional[str] = Cookie(default=None, alias="ai_extension_session"),
    wiki_ai_extension_session: Optional[str] = Cookie(default=None, alias="wiki_ai_extension_session"),
):
    """현재 로그인 사용자 이름을 반환한다."""
    if settings.is_mediawiki_mock:
        username = "MockUser"
        return {"username": username, "is_queue_admin": is_queue_admin(username)}

    if sid := resolve_session_id(ai_extension_session, wiki_ai_extension_session):
        if sess := get_session(sid):
            username = sess["username"]
            return {"username": username, "is_queue_admin": is_queue_admin(username)}

    if bootstrapped := bootstrap_session_from_wiki_cookies(dict(request.cookies), response):
        username = bootstrapped["username"]
        return {"username": username, "is_queue_admin": is_queue_admin(username)}

    return JSONResponse(status_code=401, content={"detail": "로그인이 필요합니다."})


@app.get("/")
async def serve_test_ui():
    """문서 생성 테스트 UI HTML을 제공한다."""
    return _serve_html("test_index.html")


@app.get("/templates", response_model=list[TemplateInfo])
async def get_templates():
    """사용 가능한 위키 템플릿 목록을 반환한다."""
    return [TemplateInfo(**t) for t in list_templates_for_ui()]


@app.get("/dcimport")
async def serve_dcimport_ui():
    """디시인사이드 가져오기 UI HTML을 제공한다."""
    return _serve_html("dcimport.html")


@app.post("/import/dcinside", response_model=GenerateResponse, responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def import_dcinside_post(body: DcImportRequest, session: dict = Depends(require_session)):
    """디시 글 URL을 받아 위키 문서 생성 작업을 큐에 넣는다."""
    try:
        parse_dc_url(body.url)
    except InvalidDcUrlError as exc:
        return _error_response(400, exc.code, str(exc))

    return _dispatch(
        session,
        "dcimport",
        url=body.url.strip(),
        instruction=body.instruction,
        page_title=body.page_title,
        template_name=body.template_name,
    )


@app.get("/pages")
async def list_pages(prefix: str = "", limit: int = 50):
    """접두사로 위키 페이지 제목 목록을 조회한다."""
    return list_page_titles(prefix=prefix, limit=min(limit, 100))


@app.get("/append")
async def serve_append_ui():
    """문서 추가 UI HTML을 제공한다."""
    return _serve_html("append.html")


@app.post("/append", response_model=GenerateResponse, responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def append_to_document(
    session: dict = Depends(require_session),
    page_title: str = Form(...),
    text: str = Form(...),
    instruction: str = Form(None),
    images: list[UploadFile] = File(default=[]),
):
    """기존 위키 페이지에 AI 생성 내용을 추가하는 작업을 큐에 넣는다."""
    if not page_title.strip():
        return _error_response(400, "EMPTY_PAGE_TITLE", "page_title은 비어 있을 수 없습니다.")
    if not text.strip():
        return _error_response(400, "EMPTY_TEXT", "text는 비어 있을 수 없습니다.")
    if len(text) > settings.MAX_APPEND_TEXT_LENGTH:
        return _error_response(
            400, "TEXT_TOO_LONG",
            f"텍스트는 최대 {settings.MAX_APPEND_TEXT_LENGTH:,}자까지 입력할 수 있습니다. (현재 {len(text):,}자)",
        )

    images_data, code, msg = await read_uploaded_images(images)
    if code:
        return _error_response(400, code, msg)

    return _dispatch(
        session, "append",
        page_title=page_title.strip(),
        text=text,
        instruction=instruction,
        images=images_data,
    )


@app.post("/generate", response_model=GenerateResponse, responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def generate_document(
    session: dict = Depends(require_session),
    text: str = Form(default=""),
    template_name: str = Form(...),
    page_title: str = Form(...),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """입력과 템플릿으로 새 위키 문서 생성 작업을 큐에 넣는다."""
    valid_images = [img for img in images if img.filename]
    if not text.strip() and not valid_images:
        return _error_response(400, "NO_INPUT", "텍스트 또는 AI 전송 이미지 중 하나 이상이 필요합니다.")
    if text.strip() and len(text) > settings.MAX_TEXT_LENGTH:
        return _error_response(
            400, "TEXT_TOO_LONG",
            f"텍스트는 최대 {settings.MAX_TEXT_LENGTH:,}자까지 입력할 수 있습니다. (현재 {len(text):,}자)",
        )
    if not template_name.strip():
        return _error_response(400, "EMPTY_TEMPLATE", "template_name은 비어 있을 수 없습니다.")
    if not (page_title and page_title.strip()):
        return _error_response(400, "EMPTY_PAGE_TITLE", "page_title은 비어 있을 수 없습니다.")

    images_data, code, msg = await read_uploaded_images(images)
    if code:
        return _error_response(400, code, msg)

    representative_data, rep_code, rep_msg = await read_representative_image(representative_image)
    if rep_code:
        return _error_response(400, rep_code, rep_msg)

    return _dispatch(
        session, "generate",
        text=text,
        template_name=template_name,
        page_title=(page_title or "").strip(),
        images=images_data,
        representative_image=representative_data,
    )


@app.get("/drafts", response_model=list[DraftListItem])
async def list_user_drafts(session: dict = Depends(require_session)):
    """로그인 사용자의 새 문서 생성 임시저장 목록을 반환한다."""
    return [DraftListItem(**item) for item in list_drafts_for_session(session)]


@app.get("/drafts/{draft_id}", response_model=DraftDetail)
async def get_user_draft(draft_id: str, session: dict = Depends(require_session)):
    """임시저장 한 건의 상세 정보를 반환한다. 소유자와 관리자만 조회 가능하다."""
    draft = get_draft_for_session(session, draft_id)
    if not draft:
        return _error_response(404, "DRAFT_NOT_FOUND", "임시저장 문서를 찾을 수 없습니다.")
    return DraftDetail(**draft_detail(draft))


@app.post("/drafts", response_model=DraftDetail)
async def save_user_draft(
    session: dict = Depends(require_session),
    draft_id: str | None = Form(None),
    template_name: str = Form(""),
    template_custom: str = Form(""),
    page_title: str = Form(""),
    text: str = Form(""),
    label: str = Form(""),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """새 문서 생성 폼을 임시저장한다. 이미지는 서버에 보관된다."""
    if not page_title.strip() and not text.strip() and not any(img.filename for img in images):
        if representative_image is None or not representative_image.filename:
            if not draft_id:
                return _error_response(400, "EMPTY_DRAFT", "저장할 내용이 없습니다.")

    images_data, code, msg = await read_draft_uploaded_images(images)
    if code:
        return _error_response(400, code, msg)

    representative_data, rep_code, rep_msg = await read_draft_representative_image(representative_image)
    if rep_code:
        return _error_response(400, rep_code, rep_msg)

    try:
        saved = save_generate_draft(
            session,
            draft_id=(draft_id or "").strip() or None,
            template_name=template_name.strip(),
            template_custom=template_custom.strip(),
            page_title=page_title.strip(),
            text=text,
            label=label.strip(),
            ai_images=images_data or [],
            representative_image=representative_data,
        )
    except LookupError:
        return _error_response(404, "DRAFT_NOT_FOUND", "임시저장 문서를 찾을 수 없습니다.")
    except ValueError as exc:
        if str(exc) == "draft_limit_reached":
            return _error_response(
                400,
                "DRAFT_LIMIT_REACHED",
                f"임시저장은 최대 {settings.DRAFT_MAX_PER_USER}개까지 보관할 수 있습니다.",
            )
        raise

    return DraftDetail(**saved)


@app.get("/drafts/{draft_id}/images/{image_id}")
async def get_user_draft_image(
    draft_id: str,
    image_id: str,
    session: dict = Depends(require_session),
):
    """임시저장 이미지를 반환한다. 소유자와 관리자만 조회 가능하다."""
    found = get_image_file(session, draft_id, image_id)
    if not found:
        return _error_response(404, "DRAFT_IMAGE_NOT_FOUND", "임시저장 이미지를 찾을 수 없습니다.")
    path, mime = found
    return FileResponse(path, media_type=mime)


@app.delete("/drafts/{draft_id}")
async def delete_user_draft(draft_id: str, session: dict = Depends(require_session)):
    """임시저장 문서를 삭제한다."""
    if not delete_draft(session, draft_id):
        return _error_response(404, "DRAFT_NOT_FOUND", "임시저장 문서를 찾을 수 없습니다.")
    return {"ok": True, "draft_id": draft_id}


@app.get("/limits")
async def get_limits():
    """입력 길이·이미지 등 API 제한값을 반환한다."""
    return {
        "max_text_length": settings.MAX_TEXT_LENGTH,
        "max_append_text_length": settings.MAX_APPEND_TEXT_LENGTH,
        "max_images": settings.MAX_IMAGES,
        "max_image_size_mb": settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024),
        "dc_max_images": settings.DC_MAX_IMAGES,
    }


@app.get("/admin/queue")
async def serve_admin_queue_ui():
    """운영자용 실패 대기열 UI HTML을 제공한다."""
    return _serve_html("test_index.html")


@app.get("/admin/queue/jobs", response_model=list[AdminQueueJobInfo])
async def list_admin_queue_jobs(_session: dict = Depends(require_queue_admin), limit: int = 100):
    """운영자용 실패 대기열 작업 목록을 반환한다."""
    return [AdminQueueJobInfo(**job) for job in list_failed_jobs(limit=min(limit, 200))]


@app.get("/admin/queue/jobs/{queue_id}", response_model=AdminQueueJobInfo)
async def get_admin_queue_job(queue_id: str, _session: dict = Depends(require_queue_admin)):
    """운영자용 대기열 작업 한 건의 상세 정보를 반환한다."""
    job = get_job(queue_id)
    if not job:
        return _error_response(404, "QUEUE_NOT_FOUND", "대기열 작업을 찾을 수 없습니다.")
    return AdminQueueJobInfo(**admin_job_view(job))


@app.post("/admin/queue/jobs/{queue_id}/retry", response_model=GenerateResponse, responses={404: {"model": ErrorResponse}, 400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def retry_admin_queue_job(queue_id: str, session: dict = Depends(require_queue_admin)):
    """운영자가 실패한 대기열 작업을 다시 Celery에 등록한다."""
    job = get_job(queue_id)
    if not job:
        return _error_response(404, "QUEUE_NOT_FOUND", "대기열 작업을 찾을 수 없습니다.")
    if job.get("status") not in ("failed", "queued"):
        return _error_response(400, "QUEUE_NOT_RETRYABLE", "재시도할 수 없는 상태입니다.")

    task_fn = TASK_BY_TYPE.get(job.get("job_type"))
    if not task_fn:
        return _error_response(400, "UNKNOWN_JOB_TYPE", "알 수 없는 작업 유형입니다.")
    if err := _require_openrouter():
        return err

    payload = dict(job.get("payload") or {})
    payload["wiki_cookies"] = session.get("wiki_cookies", payload.get("wiki_cookies", {}))
    payload["wiki_username"] = session.get("username")

    try:
        task = task_fn.delay(**celery_kwargs(payload))
        mark_requeued(queue_id, task.id)
    except redis.RedisError as exc:
        return _error_response(503, "QUEUE_UNAVAILABLE", f"Celery 큐 연결 실패: {exc}")

    return GenerateResponse(task_id=task.id, queue_id=queue_id, message="대기열 작업을 다시 실행합니다.")


@app.delete("/admin/queue/jobs/{queue_id}")
async def delete_admin_queue_job(queue_id: str, _session: dict = Depends(require_queue_admin)):
    """운영자가 대기열 작업을 삭제한다."""
    if not delete_job(queue_id):
        return _error_response(404, "QUEUE_NOT_FOUND", "대기열 작업을 찾을 수 없습니다.")
    return {"ok": True, "queue_id": queue_id}


@app.get("/status/{task_id}", response_model=TaskStatusResponse, responses={404: {"model": ErrorResponse}})
async def get_task_status(task_id: str):
    """Celery 작업 ID로 진행 상태와 로그를 조회한다."""
    task_result = AsyncResult(task_id, app=celery_app)
    return TaskStatusResponse(**build_task_status(task_id, task_result, celery_app))
