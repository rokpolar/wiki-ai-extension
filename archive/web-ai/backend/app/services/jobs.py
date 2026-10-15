"""문서 작업 등록 — 사전 점검 후 작업 기록을 만들고 Celery 태스크를 큐에 넣는다."""

from __future__ import annotations

from collections.abc import Callable

import redis
from kombu.exceptions import OperationalError

from app.core.config import settings
from app.core.errors import ApiError
from app.schemas import GenerateResponse
from app.services import rate_limit
from app.services.templates import validate_template_allowed
from app.storage.jobs import (
    RETRYABLE_STATUSES,
    build_task_payload,
    celery_kwargs,
    create_job,
    get_job,
    link_task,
    mark_requeued,
)
from app.tasks.documents import (
    JOB_APPEND,
    JOB_DCIMPORT,
    JOB_GENERATE,
    append_to_page_task,
    generate_wiki_doc_task,
    import_dcinside_task,
)

TASK_BY_TYPE: dict[str, Callable] = {
    JOB_GENERATE: generate_wiki_doc_task,
    JOB_APPEND: append_to_page_task,
    JOB_DCIMPORT: import_dcinside_task,
}


def ensure_openrouter_configured() -> None:
    try:
        settings.validate_openrouter_key()
    except ValueError as exc:
        raise ApiError(503, "MISSING_API_KEY", str(exc)) from exc


def ensure_template_allowed(template_name: str | None) -> None:
    if message := validate_template_allowed(template_name):
        raise ApiError(400, "TEMPLATE_BLOCKED", message)


# Redis(작업 기록)·Celery broker 연결 실패
QUEUE_ERRORS = (redis.RedisError, OperationalError)


def _queue_unavailable(exc: Exception) -> ApiError:
    return ApiError(503, "QUEUE_UNAVAILABLE", f"작업 큐에 연결하지 못했습니다: {exc}")


def enqueue_job(session: dict, job_type: str, **fields) -> GenerateResponse:
    """작업을 기록하고 Celery에 넣는다. 수정(append)은 기존 문서의 틀을 쓰므로 틀 검사를 건너뛴다."""
    ensure_openrouter_configured()
    if job_type != JOB_APPEND:
        ensure_template_allowed(fields.get("template_name"))
    rate_limit.check_job(session)

    payload = build_task_payload(job_type=job_type, session=session, **fields)
    try:
        queue_id = create_job(username=session["username"], job_type=job_type, payload=payload)
        task = TASK_BY_TYPE[job_type].delay(**celery_kwargs(payload))
        link_task(queue_id, task.id)
    except QUEUE_ERRORS as exc:
        raise _queue_unavailable(exc) from exc
    return GenerateResponse(task_id=task.id, queue_id=queue_id)


def retry_job(queue_id: str, session: dict) -> GenerateResponse:
    """운영자가 실패한 작업을 다시 실행한다. 입력은 그대로, 위키 자격 정보는 운영자 것으로 바꾼다."""
    job = get_job(queue_id)
    if not job:
        raise ApiError(404, "QUEUE_NOT_FOUND", "대기열 작업을 찾을 수 없습니다.")
    if job.get("status") not in RETRYABLE_STATUSES:
        raise ApiError(400, "QUEUE_NOT_RETRYABLE", "재시도할 수 없는 상태입니다.")
    task_fn = TASK_BY_TYPE.get(job.get("job_type"))
    if not task_fn:
        raise ApiError(400, "UNKNOWN_JOB_TYPE", "알 수 없는 작업 유형입니다.")
    ensure_openrouter_configured()

    payload = dict(job.get("payload") or {})
    ensure_template_allowed(payload.get("template_name"))
    payload["wiki_cookies"] = session.get("wiki_cookies") or {}
    payload["wiki_username"] = session.get("username")
    try:
        task = task_fn.delay(**celery_kwargs(payload))
        mark_requeued(queue_id, task.id)
    except QUEUE_ERRORS as exc:
        raise _queue_unavailable(exc) from exc
    return GenerateResponse(
        task_id=task.id, queue_id=queue_id, message="대기열 작업을 다시 실행합니다."
    )
