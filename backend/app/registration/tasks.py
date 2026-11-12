"""Celery tasks for registration approval from DC gallery posts. Beat calls
registration.tick_check to enqueue new applications. registration.verify_post checks one
post and removes the Wiki pending group unless dry-run is enabled.
"""

from __future__ import annotations

import time
from functools import lru_cache

from app.celery_app import QUEUE_REGISTRATION, celery_app
from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.integrations.dcinside import DcError, DcParseError, DcPostData
from app.registration.alerts import ParseFailureMonitor
from app.registration.dc_client import GallogActivity, RegistrationDcClient
from app.registration.matcher import has_registration_keyword, match_pending_usernames
from app.registration.state import ApprovalPost, ApprovalState, BindingConflict
from app.registration.wiki_approval import WikiApprovalClient, WikiApprovalError
from app.storage.admin_logs import append_admin_log

FINAL_STATUSES = frozenset({"rejected", "private", "dry_run", "approved", "failed", "needs_review"})
DISCOVERY_MAX_PAGES = 20
DISCOVERY_DEADLINE_SEC = 30


@lru_cache(maxsize=4)
def _state_for(db_path: str) -> ApprovalState:
    return ApprovalState(db_path)


def _state() -> ApprovalState:
    """Reuse ApprovalState to initialize its schema once per worker process."""
    return _state_for(settings.AUTO_APPROVAL_DB_PATH)


def _log(
    message: str,
    *,
    level: str = "info",
    step: str,
    post_no: int | None = None,
    username: str | None = None,
) -> None:
    append_admin_log(
        message,
        level=level,
        step=step,
        username=username,
        source="auto_approval",
        extra={"post_no": post_no} if post_no is not None else {},
    )


class _Finished(Exception):
    """Stop verification after a terminal decision; used for normal control flow."""

    def __init__(self, result: dict):
        super().__init__(result.get("status"))
        self.result = result


def _watch(monitor: ParseFailureMonitor, parser_name: str, fn, *args, **kwargs):
    """Record parser results; only DcParseError counts as a structural failure."""
    try:
        result = fn(*args, **kwargs)
    except DcParseError as exc:
        monitor.record_failure(parser_name, str(exc))
        raise
    monitor.record_success(parser_name)
    return result


# ─── tick ──────────────────────────────────────────────────────────────────


def _discover_and_enqueue(state: ApprovalState, monitor: ParseFailureMonitor) -> dict:
    dc = RegistrationDcClient()
    checkpoint = state.scan_checkpoint()
    cursor = state.get_cursor()
    started = time.monotonic()
    page = max(1, (checkpoint or {}).get("next_page", 1) - 1)
    scanned = discovered = 0
    upper = (checkpoint or {}).get("upper")
    try:
        while scanned < DISCOVERY_MAX_PAGES and time.monotonic() - started < DISCOVERY_DEADLINE_SEC:
            posts = _watch(
                monitor,
                "gallery_list",
                dc.fetch_gallery_list,
                settings.AUTO_APPROVAL_GALLERY_ID,
                page=page,
            )
            scanned += 1
            if not posts:
                if upper is not None:
                    state.set_cursor(upper)
                state.save_scan(None)
                break
            latest = max(post.post_no for post in posts)
            if cursor is None:
                state.set_cursor(latest)
                return {"status": "initialized", "cursor": latest}
            if upper is None:
                upper = latest
            prior_boundary = (checkpoint or {}).get("boundary")
            if checkpoint and page == checkpoint.get("next_page", 1) - 1:
                if prior_boundary and prior_boundary not in {p.post_no for p in posts}:
                    state.save_scan({"upper": upper, "next_page": 1, "boundary": None})
                    return {"status": "scan_restarted", "cursor": cursor}
            discovered += sum(
                state.register_post(post)
                for post in sorted(posts, key=lambda p: p.post_no)
                if cursor < post.post_no <= upper
            )
            if min(post.post_no for post in posts) <= cursor:
                state.set_cursor(upper)
                state.save_scan(None)
                break
            page += 1
            state.save_scan(
                {"upper": upper, "next_page": page, "boundary": min(post.post_no for post in posts)}
            )
        else:
            state.save_scan(
                {
                    "upper": upper,
                    "next_page": page,
                    "boundary": min(post.post_no for post in posts) if posts else None,
                }
            )
    except DcError as exc:
        _log(f"가입 신청 갤러리 목록 확인 실패: {exc}", level="error", step="gallery_list")
        raise

    enqueued = 0
    for post_no in state.list_enqueueable():
        if not state.mark_queued(post_no):
            continue
        try:
            verify_post.apply_async(args=[post_no], queue=QUEUE_REGISTRATION)
        except Exception as exc:
            state.mark_retry(post_no, f"enqueue failed: {exc}", 0)
            raise
        enqueued += 1
    return {
        "status": "ok",
        "cursor": state.get_cursor(),
        "discovered": discovered,
        "enqueued": enqueued,
        "scan_pending": state.scan_checkpoint() is not None,
    }


@celery_app.task(name="registration.tick_check")
def tick_check() -> dict:
    if not settings.AUTO_APPROVAL_ENABLED:
        return {"status": "disabled"}

    client = get_redis()
    lock = client.lock(
        keys.REGISTRATION_TICK_LOCK,
        timeout=max(120, settings.AUTO_APPROVAL_INTERVAL_SEC - 2),
        blocking_timeout=0,
    )
    if not lock.acquire(blocking=False):
        return {"status": "locked"}
    try:
        state = _state()
        recovered = state.recover_stale()
        monitor = ParseFailureMonitor(client)
        if monitor.circuit_open("gallery_list"):
            return {"status": "parser_circuit_open", "recovered": recovered}
        return {**_discover_and_enqueue(state, monitor), "recovered": recovered}
    finally:
        if lock.owned():
            lock.release()


# ─── verify ────────────────────────────────────────────────────────────────


def _finish(
    state: ApprovalState,
    post_no: int,
    status: str,
    detail: str,
    *,
    username: str | None = None,
    log_level: str | None = None,
    log_step: str | None = None,
    result: dict | None = None,
) -> None:
    """Store the terminal decision, log when needed and end verification with _Finished."""
    state.finish(post_no, status, detail, wiki_username=username)
    if log_level:
        _log(detail, level=log_level, step=log_step or status, post_no=post_no, username=username)
    raise _Finished({"status": status, **(result or {})})


def _load_post(
    state, post_no, dc: RegistrationDcClient, monitor, record: ApprovalPost
) -> DcPostData:
    try:
        post = _watch(monitor, "post_view", dc.fetch_post, record.url)
    except DcError as exc:
        if exc.retryable:
            raise
        _finish(
            state,
            post_no,
            "rejected",
            f"가입 신청 글 거절: {exc}",
            log_level="warn",
            log_step="post_view",
            result={"reason": str(exc)},
        )
    if not has_registration_keyword(post.title):
        _finish(
            state,
            post_no,
            "rejected",
            "제목에 가입/신청 키워드가 없습니다.",
            result={"reason": "keyword"},
        )
    return post


def _match_pending_user(state, post_no, post: DcPostData) -> str:
    matches = match_pending_usernames(post.body_text, WikiApprovalClient().list_pending_users())
    if len(matches) == 1:
        return matches[0]
    detail = (
        "본문에서 pending 계정을 찾지 못했습니다."
        if not matches
        else "본문에 pending 계정이 여러 개 있어 승인 대상을 확정할 수 없습니다."
    )
    _finish(state, post_no, "rejected", detail, result={"reason": "pending_match"})


def _check_activity(state, post_no, post, username, dc, monitor) -> GallogActivity:
    activity = _watch(
        monitor,
        "gallog",
        dc.count_gallery_activity,
        post.author_uid or "",
        settings.AUTO_APPROVAL_REQUIRED_GALLERY,
        threshold=settings.AUTO_APPROVAL_MIN_POSTS,
    )
    if activity.private:
        _finish(
            state,
            post_no,
            "private",
            "갤로그 게시글 비공개로 활동량 확인 불가",
            username=username,
            log_level="warn",
            log_step="gallog_private",
        )
    if not activity.threshold_reached:
        detail = (
            f"{settings.AUTO_APPROVAL_REQUIRED_GALLERY} 활동량 "
            f"{activity.post_count}/{settings.AUTO_APPROVAL_MIN_POSTS}"
        )
        _finish(
            state,
            post_no,
            "rejected",
            detail,
            username=username,
            result={"reason": "activity", "count": activity.post_count},
        )
    return activity


def _verify(state: ApprovalState, record: ApprovalPost) -> dict:
    post_no = record.post_no
    previous = state.latest_attempt(post_no)
    if previous and previous["status"] in {"writing", "uncertain", "confirmed"}:
        reconciled = WikiApprovalClient().reconcile_attempt(previous)
        if reconciled["status"] == "confirmed":
            state.update_attempt(previous["attempt_id"], "confirmed", reconciled)
            state.finish(
                post_no,
                "approved",
                "권한 변경 로그와 현재 그룹으로 승인 확인",
                wiki_username=previous["username"],
            )
            return {"status": "approved", "username": previous["username"], "reconciled": True}
        state.update_attempt(previous["attempt_id"], "needs_review", reconciled)
        state.finish(
            post_no,
            "needs_review",
            "불확실한 권한 변경은 운영자 확인 필요",
            wiki_username=previous["username"],
        )
        return {"status": "needs_review", "reason": reconciled["status"]}
    dc = RegistrationDcClient()
    monitor = ParseFailureMonitor()

    post = _load_post(state, post_no, dc, monitor, record)
    username = _match_pending_user(state, post_no, post)
    activity = _check_activity(state, post_no, post, username, dc, monitor)

    try:
        state.reserve_binding(post_no, post.author_uid or "", username)
    except BindingConflict as exc:
        _finish(
            state,
            post_no,
            "rejected",
            f"1:1 바인딩 충돌: {exc}",
            username=username,
            log_level="warn",
            log_step="binding",
            result={"reason": "binding"},
        )

    if settings.AUTO_APPROVAL_DRY_RUN:
        detail = (
            f"dry-run 승인 후보: {settings.AUTO_APPROVAL_REQUIRED_GALLERY} {activity.post_count}건"
        )
        _finish(
            state,
            post_no,
            "dry_run",
            detail,
            username=username,
            log_level="info",
            log_step="dry_run",
            result={"username": username},
        )

    wiki = WikiApprovalClient()
    _, groups = wiki.user_groups(username)
    attempt = state.begin_attempt(post_no, username, groups)
    try:
        result = wiki.remove_pending(
            username, reason=f"upza 자동가입 승인: 글 #{post_no}, attempt={attempt['attempt_id']}"
        )
    except Exception as exc:
        state.update_attempt(attempt["attempt_id"], "uncertain", {"error": type(exc).__name__})
        state.finish(post_no, "uncertain", "권한 변경 결과 확인 필요", wiki_username=username)
        raise
    state.update_attempt(attempt["attempt_id"], "confirmed", {"groups": list(result.final_groups)})
    detail = f"pending 제거 및 그룹 재검증 완료: {','.join(result.final_groups)}"
    state.finish(post_no, "approved", detail, wiki_username=result.username)
    _log(detail, step="approved", post_no=post_no, username=result.username)
    return {"status": "approved", "username": result.username}


@celery_app.task(
    bind=True,
    name="registration.verify_post",
    rate_limit=settings.AUTO_APPROVAL_VERIFY_RATE_LIMIT,
    max_retries=settings.AUTO_APPROVAL_MAX_RETRIES,
)
def verify_post(self, post_no: int) -> dict:
    state = _state()
    record = state.get_post(post_no)
    if not record:
        return {"status": "missing", "post_no": post_no}
    if record.status in FINAL_STATUSES:
        return {"status": record.status, "post_no": post_no, "idempotent": True}
    if not state.mark_running(post_no):
        return {"status": "already_running", "post_no": post_no}

    try:
        return _verify(state, record)
    except _Finished as finished:
        return finished.result
    except (DcError, WikiApprovalError) as exc:
        attempt = state.latest_attempt(post_no)
        if attempt and attempt["status"] == "uncertain":
            return {"status": "uncertain", "post_no": post_no, "reason": "reconcile_required"}
        source = "디시 검증" if isinstance(exc, DcError) else "MediaWiki 승인"
        retryable = getattr(exc, "retryable", True)
        if not retryable or record.attempts + 1 >= settings.AUTO_APPROVAL_MAX_RETRIES:
            state.finish(post_no, "failed", str(exc))
            _log(f"{source} 최종 실패: {exc}", level="error", step="final_failure", post_no=post_no)
            return {"status": "failed", "reason": str(exc)}
        delay = settings.AUTO_APPROVAL_RETRY_DELAY_SEC * max(1, record.attempts + 1)
        state.mark_retry(post_no, str(exc), delay)
        raise self.retry(exc=exc, countdown=delay) from exc
