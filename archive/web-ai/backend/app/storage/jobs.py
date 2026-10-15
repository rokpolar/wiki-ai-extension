"""문서 작업(job) 기록 — 사용자 입력을 보관해 실패 시 운영자가 재시도할 수 있게 한다.

작업 하나는 `queue_id`로 식별되고, Celery task ID와 양방향으로 연결된다.
레코드와 인덱스는 ADMIN_STATS_RETENTION_DAYS 동안 보관된다.
"""

from __future__ import annotations

import secrets
import time
from typing import Any

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.storage.common import (
    dump_json,
    fields_match,
    in_time_range,
    load_json,
    paginate_recent,
)

STATUS_QUEUED = "queued"
STATUS_PROCESSING = "processing"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
RETRYABLE_STATUSES = (STATUS_FAILED, STATUS_QUEUED)


def _ttl() -> int:
    return settings.ADMIN_STATS_RETENTION_DAYS * 24 * 3600


def _save(queue_id: str, record: dict) -> None:
    client = get_redis()
    ttl = client.ttl(keys.job(queue_id))
    ttl = ttl if ttl and ttl > 0 else _ttl()
    client.setex(keys.job(queue_id), ttl, dump_json(record))
    if task_id := record.get("task_id"):
        client.setex(keys.job_by_task(task_id), ttl, queue_id)


def _update(queue_id: str, **updates: Any) -> dict | None:
    record = get_job(queue_id)
    if not record:
        return None
    record.update(updates, updated_at=time.time())
    _save(queue_id, record)
    return record


def _index(index_key: str, queue_id: str, score: float) -> None:
    client = get_redis()
    client.zadd(index_key, {queue_id: score})
    client.expire(index_key, _ttl())


def create_job(*, username: str, job_type: str, payload: dict[str, Any]) -> str:
    """사용자 입력을 보관하는 새 작업 기록을 만든다."""
    queue_id = secrets.token_urlsafe(16)
    now = time.time()
    record = {
        "queue_id": queue_id,
        "job_type": job_type,
        "username": username,
        "status": STATUS_QUEUED,
        "task_id": None,
        "payload": payload,
        "error": None,
        "created_at": now,
        "updated_at": now,
        "user_retry_count": 0,
        "result_page_title": None,
        "result_url": None,
        "models_used": [],
    }
    get_redis().setex(keys.job(queue_id), _ttl(), dump_json(record))
    _index(keys.jobs_by_user(username), queue_id, now)
    _index(keys.JOBS_ALL, queue_id, now)
    return queue_id


def get_job(queue_id: str) -> dict | None:
    return load_json(get_redis(), keys.job(queue_id))


def get_queue_id_for_task(task_id: str) -> str | None:
    return get_redis().get(keys.job_by_task(task_id))


def link_task(queue_id: str, task_id: str) -> None:
    """작업에 Celery task ID를 연결하고 처리 중으로 표시한다."""
    _update(queue_id, task_id=task_id, status=STATUS_PROCESSING)


def mark_requeued(queue_id: str, task_id: str) -> None:
    """운영자 재시도 — 새 task ID를 연결하고 재시도 횟수를 올린다."""
    if record := get_job(queue_id):
        _update(
            queue_id,
            task_id=task_id,
            status=STATUS_PROCESSING,
            error=None,
            user_retry_count=int(record.get("user_retry_count", 0)) + 1,
        )
        get_redis().zrem(keys.JOBS_FAILED, queue_id)


def mark_completed(
    queue_id: str,
    result: dict | None = None,
    *,
    models_used: list[str] | None = None,
) -> None:
    updates: dict[str, Any] = {"status": STATUS_COMPLETED, "error": None}
    if result:
        updates["result_page_title"] = result.get("page_title") or result.get("title")
        updates["result_url"] = result.get("url")
    if models_used is not None:
        updates["models_used"] = models_used
    _update(queue_id, **updates)
    get_redis().zrem(keys.JOBS_FAILED, queue_id)


def mark_failed(queue_id: str, error: str) -> None:
    if _update(queue_id, status=STATUS_FAILED, error=error):
        _index(keys.JOBS_FAILED, queue_id, time.time())


def delete_job(queue_id: str) -> bool:
    """작업 기록과 관련 인덱스를 모두 지운다."""
    record = get_job(queue_id)
    if not record:
        return False
    client = get_redis()
    if task_id := record.get("task_id"):
        client.delete(keys.job_by_task(task_id))
    if username := record.get("username"):
        client.zrem(keys.jobs_by_user(username), queue_id)
    client.zrem(keys.JOBS_FAILED, queue_id)
    client.zrem(keys.JOBS_ALL, queue_id)
    client.delete(keys.job(queue_id))
    return True


def admin_job_view(job: dict) -> dict:
    """운영자에게 보여줄 작업 상세. 위키 쿠키 값은 키 이름만 남긴다."""
    payload = dict(job.get("payload") or {})
    if cookies := payload.get("wiki_cookies"):
        payload["wiki_cookies"] = {"_keys": list(cookies.keys())}
    return {
        "queue_id": job["queue_id"],
        "job_type": job["job_type"],
        "username": job.get("username"),
        "status": job.get("status"),
        "task_id": job.get("task_id"),
        "error": job.get("error"),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
        "user_retry_count": job.get("user_retry_count", 0),
        "payload": payload,
        "image_count": len(payload.get("images") or []),
        "text_length": len(str(payload.get("text") or "")),
        "page_title": payload.get("page_title"),
        "result_page_title": job.get("result_page_title"),
        "result_url": job.get("result_url"),
        "models_used": job.get("models_used") or [],
    }


def list_failed_jobs(*, limit: int = 100) -> list[dict]:
    queue_ids = get_redis().zrevrange(keys.JOBS_FAILED, 0, max(limit - 1, 0))
    jobs = (get_job(queue_id) for queue_id in queue_ids)
    return [admin_job_view(job) for job in jobs if job and job.get("status") == STATUS_FAILED]


def list_jobs_for_admin(
    *,
    username: str | None = None,
    job_type: str | None = None,
    status: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """운영자 대시보드용 작업 목록을 필터·페이지네이션해 반환한다."""
    filters = {"username": username, "job_type": job_type, "status": status}

    def matches(job: dict) -> bool:
        created = float(job.get("created_at") or 0)
        return fields_match(job, filters) and in_time_range(created, from_ts, to_ts)

    page, total = paginate_recent(
        get_redis(), keys.JOBS_ALL, load=get_job, matches=matches, limit=limit, offset=offset
    )
    return [admin_job_view(job) for job in page], total


def build_task_payload(*, job_type: str, session: dict, **fields: Any) -> dict[str, Any]:
    """세션과 입력 필드로 Celery에 넘길 작업 페이로드를 만든다."""
    return {
        "job_type": job_type,
        **fields,
        "wiki_cookies": session.get("wiki_cookies", {}),
        "wiki_username": session.get("username"),
    }


def celery_kwargs(payload: dict) -> dict:
    """job_type을 뺀 Celery task 인자를 만든다."""
    return {k: v for k, v in payload.items() if k != "job_type"}
