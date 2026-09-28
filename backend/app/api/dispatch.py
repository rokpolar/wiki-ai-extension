"""문서 작업을 대기열과 Celery에 등록하는 공통 경로.

`dispatch()`는 세 가지 사전 점검(API 키·차단된 틀·운영자 권한)을 통과한 요청만
큐에 넣는다. 점검에 걸리면 곧바로 오류 응답을 돌려준다.
"""

from collections.abc import Callable

import redis
from fastapi.responses import JSONResponse

from app.api.responses import error_response
from app.core.config import settings
from app.schemas import GenerateResponse
from app.services.auth import is_queue_admin
from app.services.templates import validate_template_allowed
from app.storage.job_queue import build_task_payload, celery_kwargs, create_job, link_task
from app.worker import append_to_page_task, generate_wiki_doc_task, import_dcinside_task

TASK_BY_TYPE: dict[str, Callable] = {
    "generate": generate_wiki_doc_task,
    "append": append_to_page_task,
    "dcimport": import_dcinside_task,
}

# 틀 차단 검사가 필요한 작업 종류 (수정 작업은 기존 문서의 틀을 그대로 쓴다)
TEMPLATE_CHECKED_JOB_TYPES = ("generate", "dcimport")


def require_openrouter() -> JSONResponse | None:
    """OpenRouter API 키가 없으면 503 오류 응답을 반환한다."""
    try:
        settings.validate_openrouter_key()
    except ValueError as exc:
        return error_response(503, "MISSING_API_KEY", str(exc))
    return None


def check_template_allowed(template_name: str | None) -> JSONResponse | None:
    """차단 목록에 있는 틀이면 400 오류 응답을 반환한다."""
    if not template_name:
        return None
    if message := validate_template_allowed(template_name):
        return error_response(400, "TEMPLATE_BLOCKED", message)
    return None


def _check_blocked_template(job_type: str, fields: dict) -> JSONResponse | None:
    """generate/dcimport 작업에서 차단된 틀 사용을 거부한다."""
    if job_type not in TEMPLATE_CHECKED_JOB_TYPES:
        return None
    return check_template_allowed(fields.get("template_name"))


def _check_dcimport_admin(job_type: str, session: dict) -> JSONResponse | None:
    """dcimport 작업은 운영자만 큐에 넣을 수 있다."""
    if job_type != "dcimport":
        return None
    if is_queue_admin(session.get("username"), wiki_cookies=session.get("wiki_cookies")):
        return None
    return error_response(403, "FORBIDDEN", "디시 import는 운영자만 사용할 수 있습니다.")


def enqueue(session: dict, job_type: str, task_fn: Callable, **fields) -> tuple[str, str]:
    """세션 정보로 큐 작업을 만들고 Celery 태스크를 등록해 (queue_id, task_id) 를 반환한다."""
    payload = build_task_payload(job_type=job_type, session=session, **fields)
    queue_id = create_job(username=session["username"], job_type=job_type, payload=payload)
    task = task_fn.delay(**celery_kwargs(payload))
    link_task(queue_id, task.id)
    return queue_id, task.id


def dispatch(session: dict, job_type: str, **fields):
    """사전 점검을 거쳐 작업 종류별 Celery 작업을 큐에 넣는다.

    성공하면 GenerateResponse, 실패하면 오류 JSONResponse를 반환한다.
    점검은 순서대로 하며, 앞선 점검에서 걸리면 뒤 점검은 하지 않는다.
    """
    if err := require_openrouter():
        return err
    if err := _check_blocked_template(job_type, fields):
        return err
    if err := _check_dcimport_admin(job_type, session):
        return err

    try:
        queue_id, task_id = enqueue(session, job_type, TASK_BY_TYPE[job_type], **fields)
    except redis.RedisError as exc:
        return error_response(503, "QUEUE_UNAVAILABLE", f"Celery 큐 연결 실패: {exc}")

    return GenerateResponse(task_id=task_id, queue_id=queue_id)
