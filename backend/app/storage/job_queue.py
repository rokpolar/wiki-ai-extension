"""Durable job queue: preserves user input when OpenRouter/Celery tasks fail."""

from __future__ import annotations

import json
import secrets
import time
from typing import Any

import redis

from app.core.config import settings

QUEUE_KEY_PREFIX = "ai_extension:queue:"
TASK_INDEX_PREFIX = "ai_extension:queue:task:"
USER_INDEX_PREFIX = "ai_extension:queue:user:"
FAILED_INDEX_KEY = "ai_extension:queue:failed"
ALL_INDEX_KEY = "ai_extension:queue:all"

# 운영자 대시보드 조회 한도
MAX_ADMIN_PAGE_SIZE = 500
# 필터링을 위해 한 번에 훑어보는 최근 작업 수
MAX_ADMIN_SCAN = 5000
ADMIN_SCAN_MARGIN = 500
# 사용자 본인 대기열 조회 개수
USER_JOB_LIST_SIZE = 50


def _job_ttl() -> int:
    """대시보드·큐 작업 레코드 Redis TTL(초)을 반환한다."""
    return settings.ADMIN_STATS_RETENTION_DAYS * 24 * 3600


def _redis() -> redis.Redis:
    """큐 저장용 Redis 클라이언트를 반환한다."""
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _queue_key(queue_id: str) -> str:
    """큐 ID에 대한 Redis 키 문자열을 만든다."""
    return f"{QUEUE_KEY_PREFIX}{queue_id}"


def _task_index_key(task_id: str) -> str:
    """Celery task ID→queue ID 인덱스 키를 만든다."""
    return f"{TASK_INDEX_PREFIX}{task_id}"


def _user_index_key(username: str) -> str:
    """사용자별 큐 작업 목록 인덱스 키를 만든다."""
    return f"{USER_INDEX_PREFIX}{username}"


def _now() -> float:
    """현재 Unix 타임스탬프를 반환한다."""
    return time.time()


def _ttl(client: redis.Redis, queue_id: str) -> int:
    """큐 레코드의 남은 TTL(초)을 조회한다."""
    ttl = client.ttl(_queue_key(queue_id))
    return ttl if ttl >= 0 else _job_ttl()


def _load(client: redis.Redis, queue_id: str) -> dict | None:
    """Redis에서 큐 작업 레코드를 읽는다."""
    raw = client.get(_queue_key(queue_id))
    return json.loads(raw) if raw else None


def _save(client: redis.Redis, queue_id: str, record: dict, *, task_id: str | None = None) -> None:
    """큐 작업 레코드를 Redis에 저장하고 task 인덱스를 갱신한다."""
    ttl = _ttl(client, queue_id)
    client.setex(_queue_key(queue_id), ttl, json.dumps(record, ensure_ascii=False))
    if task_id:
        client.setex(_task_index_key(task_id), ttl, queue_id)


def _patch(queue_id: str, **updates) -> None:
    """큐 레코드 필드를 부분 갱신하고 저장한다."""
    client = _redis()
    record = _load(client, queue_id)
    if not record:
        return
    record.update(updates)
    record["updated_at"] = _now()
    _save(client, queue_id, record)


def _add_to_index(
    client: redis.Redis, index_key: str, queue_id: str, score: float, ttl: int
) -> None:
    """정렬 인덱스에 큐 ID를 추가하고 인덱스 자체의 TTL을 갱신한다."""
    client.zadd(index_key, {queue_id: score})
    client.expire(index_key, ttl)


def _attach_task(queue_id: str, task_id: str, **updates) -> None:
    """큐 작업에 Celery task ID를 연결하고 처리 중 상태로 갱신한다."""
    client = _redis()
    record = _load(client, queue_id)
    if not record:
        return
    record.update({"task_id": task_id, "status": "processing", "updated_at": _now(), **updates})
    _save(client, queue_id, record, task_id=task_id)


def create_job(*, username: str, job_type: str, payload: dict[str, Any]) -> str:
    """사용자 입력을 보관하는 새 큐 작업을 생성한다."""
    queue_id = secrets.token_urlsafe(16)
    now = _now()
    record = {
        "queue_id": queue_id,
        "job_type": job_type,
        "username": username,
        "status": "queued",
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

    client = _redis()
    ttl = _job_ttl()
    client.setex(_queue_key(queue_id), ttl, json.dumps(record, ensure_ascii=False))
    _add_to_index(client, _user_index_key(username), queue_id, now, ttl)
    _add_to_index(client, ALL_INDEX_KEY, queue_id, now, ttl)
    return queue_id


def link_task(queue_id: str, task_id: str) -> None:
    """큐 작업에 Celery task ID를 연결하고 상태를 처리 중으로 바꾼다."""
    _attach_task(queue_id, task_id)


def get_queue_id_for_task(task_id: str) -> str | None:
    """Celery task ID로 대응하는 queue ID를 조회한다."""
    return _redis().get(_task_index_key(task_id))


def get_job(queue_id: str) -> dict | None:
    """queue ID로 큐 작업 전체 레코드를 조회한다."""
    return _load(_redis(), queue_id)


def mark_completed(
    queue_id: str,
    result: dict | None = None,
    *,
    models_used: list[str] | None = None,
) -> None:
    """큐 작업 상태를 완료로 표시하고 결과 메타를 저장한다."""
    updates: dict[str, Any] = {"status": "completed", "error": None}
    if result:
        updates["result_page_title"] = result.get("page_title") or result.get("title")
        updates["result_url"] = result.get("url")
    if models_used is not None:
        updates["models_used"] = models_used
    _patch(queue_id, **updates)
    _redis().zrem(FAILED_INDEX_KEY, queue_id)


def mark_failed(queue_id: str, error: str) -> None:
    """큐 작업 상태를 실패로 표시하고 오류 메시지를 저장한다."""
    _patch(queue_id, status="failed", error=error)
    _add_to_index(_redis(), FAILED_INDEX_KEY, queue_id, _now(), _job_ttl())


def delete_job(queue_id: str) -> bool:
    """대기열 작업을 Redis에서 삭제하고 관련 인덱스를 정리한다."""
    client = _redis()
    record = _load(client, queue_id)
    if not record:
        return False

    if task_id := record.get("task_id"):
        client.delete(_task_index_key(task_id))
    if username := record.get("username"):
        client.zrem(_user_index_key(username), queue_id)
    client.zrem(FAILED_INDEX_KEY, queue_id)
    client.zrem(ALL_INDEX_KEY, queue_id)
    client.delete(_queue_key(queue_id))
    return True


def mark_requeued(queue_id: str, task_id: str) -> None:
    """재시도 시 큐 작업을 처리 중으로 갱신하고 재시도 횟수를 올린다."""
    record = get_job(queue_id)
    if not record:
        return
    _attach_task(
        queue_id,
        task_id,
        error=None,
        user_retry_count=int(record.get("user_retry_count", 0)) + 1,
    )


def list_failed_jobs(*, limit: int = 100) -> list[dict]:
    """운영자용 실패 대기열 작업 목록을 반환한다."""
    client = _redis()
    queue_ids = client.zrevrange(FAILED_INDEX_KEY, 0, max(limit - 1, 0))
    jobs = []
    for queue_id in queue_ids:
        job = get_job(queue_id)
        if job and job.get("status") == "failed":
            jobs.append(admin_job_view(job))
    return jobs


def admin_job_view(job: dict) -> dict:
    """운영자에게 노출할 큐 작업 상세 뷰를 만든다."""
    payload = dict(job.get("payload") or {})
    cookies = payload.get("wiki_cookies") or {}
    if cookies:
        payload["wiki_cookies"] = {"_keys": list(cookies.keys())}
    images = payload.get("images") or []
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
        "image_count": len(images),
        "text_length": len(str(payload.get("text") or "")),
        "page_title": payload.get("page_title"),
        "result_page_title": job.get("result_page_title"),
        "result_url": job.get("result_url"),
        "models_used": job.get("models_used") or [],
    }


def _job_matches_admin_filters(
    job: dict,
    *,
    username: str | None,
    job_type: str | None,
    status: str | None,
    from_ts: float | None,
    to_ts: float | None,
) -> bool:
    if username and job.get("username") != username:
        return False
    if job_type and job.get("job_type") != job_type:
        return False
    if status and job.get("status") != status:
        return False
    created = float(job.get("created_at") or 0)
    if from_ts is not None and created < from_ts:
        return False
    if to_ts is not None and created > to_ts:
        return False
    return True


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
    """운영자 대시보드용 작업 목록을 필터·페이지네이션해 반환한다.

    Redis에는 필터용 인덱스가 없으므로 최근 항목을 넉넉히 훑어 메모리에서 걸러낸다.
    """
    client = _redis()
    limit = max(1, min(limit, MAX_ADMIN_PAGE_SIZE))
    offset = max(0, offset)
    scan_count = min(MAX_ADMIN_SCAN, offset + limit + ADMIN_SCAN_MARGIN)
    queue_ids = client.zrevrange(ALL_INDEX_KEY, 0, scan_count - 1)

    matched: list[dict] = []
    for queue_id in queue_ids:
        job = get_job(queue_id)
        if not job:
            continue
        if _job_matches_admin_filters(
            job,
            username=username,
            job_type=job_type,
            status=status,
            from_ts=from_ts,
            to_ts=to_ts,
        ):
            matched.append(admin_job_view(job))

    total = len(matched)
    return matched[offset : offset + limit], total


def list_jobs_for_user(username: str, *, status: str | None = None) -> list[dict]:
    """사용자의 최근 큐 작업 목록을 상태 필터로 반환한다."""
    queue_ids = _redis().zrevrange(_user_index_key(username), 0, USER_JOB_LIST_SIZE - 1)
    jobs = []
    for queue_id in queue_ids:
        job = get_job(queue_id)
        if job and (not status or job.get("status") == status):
            jobs.append(public_job_view(job))
    return jobs


def public_job_view(job: dict) -> dict:
    """클라이언트에 노출할 큐 작업 요약 뷰를 만든다."""
    payload = job.get("payload") or {}
    return {
        "queue_id": job["queue_id"],
        "job_type": job["job_type"],
        "status": job["status"],
        "task_id": job.get("task_id"),
        "error": job.get("error"),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
        "user_retry_count": job.get("user_retry_count", 0),
        "payload_preview": {
            k: v for k, v in payload.items() if k not in ("wiki_cookies", "images")
        },
        "image_count": len(payload.get("images") or []),
        "text_length": len(str(payload.get("text") or "")),
    }


def build_task_payload(*, job_type: str, session: dict, **fields: Any) -> dict[str, Any]:
    """세션과 필드로 Celery에 넘길 작업 페이로드를 조립한다."""
    return {
        "job_type": job_type,
        **fields,
        "wiki_cookies": session.get("wiki_cookies", {}),
        "wiki_username": session.get("username"),
    }


def celery_kwargs(payload: dict) -> dict:
    """job_type을 제외한 Celery task 인자 dict를 만든다."""
    return {k: v for k, v in payload.items() if k != "job_type"}
