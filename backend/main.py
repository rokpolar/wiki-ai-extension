from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Optional

import redis
from celery.result import AsyncResult
from fastapi import Cookie, Depends, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from admin_logs import list_admin_logs
from auth import (
    bootstrap_session_from_wiki_cookies,
    clear_session_cookie,
    create_session,
    delete_session,
    get_session,
    is_queue_admin,
    maybe_refresh_wiki_cookies,
    require_approved_session,
    require_queue_admin,
    resolve_session_id,
    set_session_cookie,
    user_auth_info,
    wiki_clientlogin,
)
from config import settings
from drafts import (
    DRAFT_TYPE_APPEND,
    DRAFT_TYPE_GENERATE,
    delete_draft,
    draft_detail,
    get_draft_for_session,
    get_image_file,
    list_drafts_for_session,
    save_append_draft,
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
    list_jobs_for_admin,
    mark_requeued,
)
from mediawiki_client import list_page_titles
from schemas import (
    AdminDashboardStats,
    AdminJobListResponse,
    AdminJobRecord,
    AdminLogEntry,
    AdminLogListResponse,
    AdminQueueJobInfo,
    BotDraftDetail,
    BotDraftListItem,
    BotDraftRejectRequest,
    BotIngestStatus,
    DcImportRequest,
    DraftDetail,
    DraftListItem,
    ErrorResponse,
    GenerateResponse,
    HealthResponse,
    TaskStatusResponse,
    TemplateInfo,
)
from usage_tracker import get_bot_ingest_stats, get_dashboard_stats
from task_status import build_task_status
from template_service import list_templates_for_ui, validate_template_allowed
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
    if settings.BOT_INGEST_ENABLED:
        from bot.sources import sync_manifest_to_redis

        added = sync_manifest_to_redis()
        if added:
            print(f"Bot ingest: {added}개 시드를 Redis에 등록했습니다.")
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


def _check_blocked_template(job_type: str, fields: dict) -> JSONResponse | None:
    """generate/dcimport 작업에서 차단된 틀 사용을 거부한다."""
    if job_type not in ("generate", "dcimport"):
        return None
    template_name = fields.get("template_name")
    if not template_name:
        return None
    if msg := validate_template_allowed(template_name):
        return _error_response(400, "TEMPLATE_BLOCKED", msg)
    return None


def _check_dcimport_admin(job_type: str, session: dict) -> JSONResponse | None:
    """dcimport 작업은 운영자만 큐에 넣을 수 있다."""
    if job_type != "dcimport":
        return None
    if not is_queue_admin(session.get("username"), wiki_cookies=session.get("wiki_cookies")):
        return _error_response(403, "FORBIDDEN", "디시 import는 운영자만 사용할 수 있습니다.")
    return None


def _dispatch(session: dict, job_type: str, **fields):
    """OpenRouter 검증 후 작업 유형별 Celery 작업을 큐에 넣는다."""
    if err := _require_openrouter():
        return err
    if err := _check_blocked_template(job_type, fields):
        return err
    if err := _check_dcimport_admin(job_type, session):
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
    return user_auth_info(wiki_username, wiki_cookies)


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
    bootstrap: bool = True,
    ai_extension_session: Optional[str] = Cookie(default=None, alias="ai_extension_session"),
    wiki_ai_extension_session: Optional[str] = Cookie(default=None, alias="wiki_ai_extension_session"),
):
    """현재 로그인 사용자 이름을 반환한다."""
    if settings.is_mediawiki_mock:
        return user_auth_info("MockUser")

    if sid := resolve_session_id(ai_extension_session, wiki_ai_extension_session):
        if sess := get_session(sid):
            sess = maybe_refresh_wiki_cookies(sid, sess, dict(request.cookies))
            return user_auth_info(sess["username"], sess.get("wiki_cookies", {}))

    if bootstrap and (
        bootstrapped := bootstrap_session_from_wiki_cookies(dict(request.cookies), response)
    ):
        return user_auth_info(
            bootstrapped["username"],
            bootstrapped.get("wiki_cookies", {}),
        )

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
async def import_dcinside_post(body: DcImportRequest, session: dict = Depends(require_queue_admin)):
    """디시 글 URL을 받아 위키 문서 생성 작업을 큐에 넣는다. (운영자 전용)"""
    try:
        parse_dc_url(body.url)
    except InvalidDcUrlError as exc:
        return _error_response(400, exc.code, str(exc))

    template_name = (body.template_name or "").strip()
    page_title = (body.page_title or "").strip()
    if not template_name:
        return _error_response(400, "EMPTY_TEMPLATE", "디시 import에는 틀을 지정해야 합니다.")
    if not page_title:
        return _error_response(400, "EMPTY_PAGE_TITLE", "디시 import에는 위키 문서 제목을 지정해야 합니다.")
    if msg := validate_template_allowed(template_name):
        return _error_response(400, "TEMPLATE_BLOCKED", msg)

    return _dispatch(
        session,
        "dcimport",
        url=body.url.strip(),
        instruction=body.instruction,
        page_title=page_title,
        template_name=template_name,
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
    session: dict = Depends(require_approved_session),
    page_title: str = Form(...),
    text: str = Form(default=""),
    instruction: str = Form(None),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """기존 위키 페이지를 AI로 편집하는 작업을 큐에 넣는다."""
    if not page_title.strip():
        return _error_response(400, "EMPTY_PAGE_TITLE", "page_title은 비어 있을 수 없습니다.")
    valid_images = [img for img in images if img.filename]
    has_rep = representative_image is not None and representative_image.filename
    has_instruction = bool((instruction or "").strip())
    if not text.strip() and not valid_images and not has_rep and not has_instruction:
        return _error_response(
            400,
            "NO_INPUT",
            "추가할 텍스트, 이미지, 지시사항 중 하나 이상이 필요합니다.",
        )
    if len(text) > settings.MAX_APPEND_TEXT_LENGTH:
        return _error_response(
            400, "TEXT_TOO_LONG",
            f"텍스트는 최대 {settings.MAX_APPEND_TEXT_LENGTH:,}자까지 입력할 수 있습니다. (현재 {len(text):,}자)",
        )

    images_data, code, msg = await read_uploaded_images(images)
    if code:
        return _error_response(400, code, msg)

    representative_data, rep_code, rep_msg = await read_representative_image(representative_image)
    if rep_code:
        return _error_response(400, rep_code, rep_msg)

    return _dispatch(
        session, "append",
        page_title=page_title.strip(),
        text=text,
        instruction=instruction,
        images=images_data,
        representative_image=representative_data,
    )


@app.post("/generate", response_model=GenerateResponse, responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
async def generate_document(
    session: dict = Depends(require_approved_session),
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
async def list_user_drafts(
    session: dict = Depends(require_approved_session),
    draft_type: str | None = None,
):
    """로그인 사용자의 임시저장 목록을 반환한다. draft_type으로 종류별로 분리 조회한다."""
    return [DraftListItem(**item) for item in list_drafts_for_session(session, draft_type)]


@app.get("/drafts/{draft_id}", response_model=DraftDetail)
async def get_user_draft(draft_id: str, session: dict = Depends(require_approved_session)):
    """임시저장 한 건의 상세 정보를 반환한다. 소유자와 관리자만 조회 가능하다."""
    draft = get_draft_for_session(session, draft_id)
    if not draft:
        return _error_response(404, "DRAFT_NOT_FOUND", "임시저장 문서를 찾을 수 없습니다.")
    return DraftDetail(**draft_detail(draft))


@app.post("/drafts", response_model=DraftDetail)
async def save_user_draft(
    session: dict = Depends(require_approved_session),
    draft_id: str | None = Form(None),
    draft_type: str = Form(DRAFT_TYPE_GENERATE),
    template_name: str = Form(""),
    template_custom: str = Form(""),
    page_title: str = Form(""),
    text: str = Form(""),
    instruction: str = Form(""),
    label: str = Form(""),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """생성/수정 폼을 임시저장한다. 종류(draft_type)별로 별개 관리되며 이미지는 서버에 보관된다."""
    has_content = page_title.strip() or text.strip() or any(img.filename for img in images)
    has_rep = representative_image is not None and representative_image.filename
    if not has_content and not has_rep and not draft_id:
        return _error_response(400, "EMPTY_DRAFT", "저장할 내용이 없습니다.")

    images_data, code, msg = await read_draft_uploaded_images(images)
    if code:
        return _error_response(400, code, msg)

    representative_data, rep_code, rep_msg = await read_draft_representative_image(representative_image)
    if rep_code:
        return _error_response(400, rep_code, rep_msg)

    try:
        if draft_type == DRAFT_TYPE_APPEND:
            saved = save_append_draft(
                session,
                draft_id=(draft_id or "").strip() or None,
                page_title=page_title.strip(),
                text=text,
                instruction=instruction,
                label=label.strip(),
                ai_images=images_data or [],
                representative_image=representative_data,
            )
        else:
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
    session: dict = Depends(require_approved_session),
):
    """임시저장 이미지를 반환한다. 소유자와 관리자만 조회 가능하다."""
    found = get_image_file(session, draft_id, image_id)
    if not found:
        return _error_response(404, "DRAFT_IMAGE_NOT_FOUND", "임시저장 이미지를 찾을 수 없습니다.")
    path, mime = found
    return FileResponse(path, media_type=mime)


@app.delete("/drafts/{draft_id}")
async def delete_user_draft(draft_id: str, session: dict = Depends(require_approved_session)):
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
    template_name = payload.get("template_name")
    if template_name:
        if msg := validate_template_allowed(template_name):
            return _error_response(400, "TEMPLATE_BLOCKED", msg)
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


@app.get("/admin/dashboard")
async def serve_admin_dashboard_ui():
    """운영자용 대시보드 UI HTML을 제공한다."""
    return _serve_html("test_index.html")


@app.get("/admin/dashboard/stats", response_model=AdminDashboardStats)
async def admin_dashboard_stats(
    _session: dict = Depends(require_queue_admin),
    days: int = 30,
):
    """OpenRouter 호출량·모델별 사용 통계를 반환한다."""
    return AdminDashboardStats(**get_dashboard_stats(days=days))


@app.get("/admin/dashboard/jobs", response_model=AdminJobListResponse)
async def admin_dashboard_jobs(
    _session: dict = Depends(require_queue_admin),
    username: str | None = None,
    job_type: str | None = None,
    status: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """문서 생성 작업 기록을 필터·페이지네이션해 반환한다."""
    items, total = list_jobs_for_admin(
        username=username or None,
        job_type=job_type or None,
        status=status or None,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=min(limit, 500),
        offset=max(offset, 0),
    )
    return AdminJobListResponse(
        items=[AdminJobRecord(**job) for job in items],
        total=total,
        limit=min(limit, 500),
        offset=max(offset, 0),
    )


@app.get("/admin/dashboard/logs", response_model=AdminLogListResponse)
async def admin_dashboard_logs(
    _session: dict = Depends(require_queue_admin),
    username: str | None = None,
    level: str | None = None,
    step: str | None = None,
    source: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """운영자 로그를 필터·페이지네이션해 반환한다."""
    items, total = list_admin_logs(
        username=username or None,
        level=level or None,
        step=step or None,
        source=source or None,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=min(limit, 500),
        offset=max(offset, 0),
    )
    return AdminLogListResponse(
        items=[AdminLogEntry(**item) for item in items],
        total=total,
        limit=min(limit, 500),
        offset=max(offset, 0),
    )


@app.get("/status/{task_id}", response_model=TaskStatusResponse, responses={404: {"model": ErrorResponse}})
async def get_task_status(task_id: str):
    """Celery 작업 ID로 진행 상태와 로그를 조회한다."""
    task_result = AsyncResult(task_id, app=celery_app)
    return TaskStatusResponse(**build_task_status(task_id, task_result, celery_app))


# ─── 부품 수집 봇 (운영자 전용) ─────────────────────────────────────────────


@app.get("/admin/bot-drafts")
async def serve_admin_bot_drafts_ui():
    """운영자용 봇 초안 검토 UI HTML을 제공한다."""
    return _serve_html("test_index.html")


@app.get("/admin/bot-drafts/status", response_model=BotIngestStatus)
async def admin_bot_ingest_status(_session: dict = Depends(require_queue_admin)):
    """봇 ingest 일일 한도·큐·서킷 상태를 반환한다."""
    from bot.tasks import is_bulk_mode

    stats = get_bot_ingest_stats()
    stats["bulk_mode"] = is_bulk_mode()
    return BotIngestStatus(**stats)


@app.post("/admin/bot/start")
async def admin_bot_start(_session: dict = Depends(require_queue_admin)):
    """대량 수집 모드를 켠다 — manifest를 재동기화하고 Beat이 연속으로 product를 enqueue하게 한다."""
    from bot.drafts import requeue_products_for_rejected_drafts
    from bot.sources import sync_manifest_to_redis
    from bot.tasks import set_bulk_mode

    added = sync_manifest_to_redis(force=True)
    requeued = requeue_products_for_rejected_drafts()
    set_bulk_mode(True)
    return {"ok": True, "bulk_mode": True, "added_sources": added, "requeued_products": requeued}


@app.post("/admin/bot/stop")
async def admin_bot_stop(_session: dict = Depends(require_queue_admin)):
    """대량 수집 모드를 끈다 — Beat은 평소처럼 2분마다 1건씩만 처리한다."""
    from bot.tasks import set_bulk_mode

    set_bulk_mode(False)
    return {"ok": True, "bulk_mode": False}


@app.get("/admin/bot-drafts/items", response_model=list[BotDraftListItem])
async def admin_list_bot_drafts(
    _session: dict = Depends(require_queue_admin),
    status: str | None = None,
    limit: int = 100,
):
    """운영자 전용 봇 초안 목록."""
    from bot.drafts import list_bot_drafts

    return [BotDraftListItem(**item) for item in list_bot_drafts(status=status, limit=min(limit, 200))]


@app.get("/admin/bot-drafts/{draft_id}", response_model=BotDraftDetail)
async def admin_get_bot_draft(draft_id: str, _session: dict = Depends(require_queue_admin)):
    """봇 초안 상세."""
    from bot.drafts import bot_draft_detail, get_bot_draft

    draft = get_bot_draft(draft_id)
    if not draft:
        return _error_response(404, "BOT_DRAFT_NOT_FOUND", "봇 초안을 찾을 수 없습니다.")
    return BotDraftDetail(**bot_draft_detail(draft))


@app.post("/admin/bot-drafts/{draft_id}/approve")
async def admin_approve_bot_draft(
    draft_id: str,
    session: dict = Depends(require_queue_admin),
    representative_image: UploadFile | None = File(None),
):
    """봇 초안을 승인해 위키에 publish한다."""
    from bot.drafts import get_bot_draft, mark_bot_draft_published
    from bot.tasks import publish_bot_draft_to_wiki

    representative_data, rep_code, rep_msg = await read_representative_image(representative_image)
    if rep_code:
        return _error_response(400, rep_code, rep_msg)

    draft = get_bot_draft(draft_id)
    if not draft:
        return _error_response(404, "BOT_DRAFT_NOT_FOUND", "봇 초안을 찾을 수 없습니다.")
    if draft.get("status") != "pending_review":
        return _error_response(400, "BOT_DRAFT_NOT_REVIEWABLE", "검토 대기 상태의 초안만 승인할 수 있습니다.")

    try:
        result = publish_bot_draft_to_wiki(
            draft,
            wiki_cookies=session.get("wiki_cookies") or {},
            wiki_username=session.get("username") or "",
            task_id=f"bot-approve-{draft_id}",
            representative_image=representative_data,
        )
    except Exception as exc:
        return _error_response(500, "WIKI_PUBLISH_FAILED", str(exc))

    mark_bot_draft_published(draft_id, url=result.get("url", ""))
    return {
        "ok": True,
        "draft_id": draft_id,
        "page_title": result.get("page_title"),
        "url": result.get("url"),
    }


@app.post("/admin/bot-drafts/{draft_id}/reject")
async def admin_reject_bot_draft(
    draft_id: str,
    body: BotDraftRejectRequest,
    _session: dict = Depends(require_queue_admin),
):
    """봇 초안을 거절한다."""
    from bot.drafts import get_bot_draft, reject_bot_draft

    if not get_bot_draft(draft_id):
        return _error_response(404, "BOT_DRAFT_NOT_FOUND", "봇 초안을 찾을 수 없습니다.")
    reject_bot_draft(draft_id, body.reason)
    return {"ok": True, "draft_id": draft_id}


@app.post("/admin/bot-drafts/reject-all")
async def admin_reject_all_bot_drafts(
    body: BotDraftRejectRequest,
    _session: dict = Depends(require_queue_admin),
):
    """검토 대기 중인 봇 초안을 모두 거절한다."""
    from bot.drafts import reject_all_pending_bot_drafts

    reason = body.reason or "전체 삭제"
    rejected = reject_all_pending_bot_drafts(reason=reason)
    return {"ok": True, "rejected": rejected}


@app.post("/admin/bot-drafts/{draft_id}/recollect")
async def admin_recollect_bot_draft(draft_id: str, _session: dict = Depends(require_queue_admin)):
    """시드를 pending으로 되돌려 재수집을 예약한다."""
    from bot.drafts import get_bot_draft, reject_bot_draft
    from bot.tasks import recollect_seed_for_draft

    draft = get_bot_draft(draft_id)
    if not draft:
        return _error_response(404, "BOT_DRAFT_NOT_FOUND", "봇 초안을 찾을 수 없습니다.")
    if not recollect_seed_for_draft(draft):
        return _error_response(400, "SEED_NOT_FOUND", "연결된 시드를 찾을 수 없습니다.")
    reject_bot_draft(draft_id, "재수집 요청")
    return {"ok": True, "draft_id": draft_id, "seed_id": draft.get("seed_id")}


@app.post("/admin/bot-seeds/sync")
async def admin_sync_bot_seeds(_session: dict = Depends(require_queue_admin)):
    """manifest 시드를 Redis에 동기화한다."""
    from bot.sources import sync_manifest_to_redis

    added = sync_manifest_to_redis(force=True)
    return {"ok": True, "added": added}
