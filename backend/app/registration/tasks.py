from __future__ import annotations

import redis
import requests

from app.core.config import settings
from app.registration.alerts import ParseFailureMonitor
from app.registration.dc_client import DcFailureKind, DcRegistrationClient, RegistrationDcError
from app.registration.matcher import has_registration_keyword, match_pending_usernames
from app.registration.state import ApprovalState, BindingConflict
from app.registration.wiki_approval import WikiApprovalClient, WikiApprovalError
from app.storage.admin_logs import append_admin_log

REGISTRATION_QUEUE = "registration"


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _state() -> ApprovalState:
    return ApprovalState(settings.AUTO_APPROVAL_DB_PATH)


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


def _handle_parse_error(
    monitor: ParseFailureMonitor,
    parser_name: str,
    error: RegistrationDcError,
) -> None:
    if error.kind == DcFailureKind.SCHEMA:
        monitor.record_failure(parser_name, str(error))


def _register_tasks(celery_app):
    @celery_app.task(name="registration.tick_check")
    def tick_check():
        if not settings.AUTO_APPROVAL_ENABLED:
            return {"status": "disabled"}

        client_redis = _redis()
        lock = client_redis.lock(
            "registration:tick-lock",
            timeout=max(25, settings.AUTO_APPROVAL_INTERVAL_SEC - 2),
            blocking_timeout=0,
        )
        if not lock.acquire(blocking=False):
            return {"status": "locked"}
        state = _state()
        monitor = ParseFailureMonitor(client_redis)
        try:
            recovered = state.recover_stale()
            if monitor.circuit_open("gallery_list"):
                return {"status": "parser_circuit_open", "recovered": recovered}
            try:
                posts = DcRegistrationClient(redis_client=client_redis).fetch_gallery_list(
                    settings.AUTO_APPROVAL_GALLERY_ID
                )
                monitor.record_success("gallery_list")
            except RegistrationDcError as exc:
                _handle_parse_error(monitor, "gallery_list", exc)
                _log(
                    f"upza 목록 확인 실패: {exc}",
                    level="error",
                    step="gallery_list",
                )
                raise

            latest = max(post.post_no for post in posts)
            cursor = state.get_cursor()
            if cursor is None:
                state.set_cursor(latest)
                _log(
                    f"자동가입 최초 cursor를 최신 글 #{latest}로 초기화했습니다.",
                    step="cursor_init",
                    post_no=latest,
                )
                return {"status": "initialized", "cursor": latest}

            discovered = 0
            for post in sorted(posts, key=lambda item: item.post_no):
                if post.post_no > cursor and state.register_post(post):
                    discovered += 1
            if latest > cursor:
                state.set_cursor(latest)

            enqueued = 0
            for post_no in state.list_enqueueable():
                if not state.mark_queued(post_no):
                    continue
                try:
                    verify_post.apply_async(args=[post_no], queue=REGISTRATION_QUEUE)
                    enqueued += 1
                except Exception as exc:
                    state.mark_retry(post_no, f"enqueue failed: {exc}", 0)
                    raise
            return {
                "status": "ok",
                "cursor": max(cursor, latest),
                "discovered": discovered,
                "enqueued": enqueued,
                "recovered": recovered,
            }
        finally:
            if lock.owned():
                lock.release()

    @celery_app.task(
        bind=True,
        name="registration.verify_post",
        rate_limit=settings.AUTO_APPROVAL_VERIFY_RATE_LIMIT,
        max_retries=settings.AUTO_APPROVAL_MAX_RETRIES,
    )
    def verify_post(self, post_no: int):
        state = _state()
        record = state.get_post(post_no)
        if not record:
            return {"status": "missing", "post_no": post_no}
        if record.status in {"rejected", "private", "dry_run", "approved", "failed"}:
            return {"status": record.status, "post_no": post_no, "idempotent": True}
        if not state.mark_running(post_no):
            return {"status": "already_running", "post_no": post_no}

        client_redis = _redis()
        monitor = ParseFailureMonitor(client_redis)
        dc_client = DcRegistrationClient(redis_client=client_redis)
        try:
            try:
                post = dc_client.fetch_post(record.url)
                monitor.record_success("post_view")
            except RegistrationDcError as exc:
                _handle_parse_error(monitor, "post_view", exc)
                if not exc.retryable:
                    state.finish(post_no, "rejected", str(exc))
                    _log(
                        f"가입 신청 글 거절: {exc}",
                        level="warn",
                        step="post_view",
                        post_no=post_no,
                    )
                    return {"status": "rejected", "reason": str(exc)}
                raise

            if not has_registration_keyword(post.title):
                state.finish(post_no, "rejected", "제목에 가입/신청 키워드가 없습니다.")
                return {"status": "rejected", "reason": "keyword"}

            pending_users = WikiApprovalClient().list_pending_users()
            matches = match_pending_usernames(post.body_text, pending_users)
            if len(matches) != 1:
                detail = (
                    "본문에서 pending 계정을 찾지 못했습니다."
                    if not matches
                    else "본문에 pending 계정이 여러 개 있어 승인 대상을 확정할 수 없습니다."
                )
                state.finish(post_no, "rejected", detail)
                return {"status": "rejected", "reason": "pending_match"}
            username = matches[0]

            try:
                activity = dc_client.count_gallery_activity(
                    post.author_uid or "",
                    settings.AUTO_APPROVAL_REQUIRED_GALLERY,
                    threshold=settings.AUTO_APPROVAL_MIN_POSTS,
                )
                monitor.record_success("gallog")
            except RegistrationDcError as exc:
                _handle_parse_error(monitor, "gallog", exc)
                raise
            if activity.private:
                detail = "갤로그 게시글 비공개로 활동량 확인 불가"
                state.finish(post_no, "private", detail, wiki_username=username)
                _log(
                    detail,
                    level="warn",
                    step="gallog_private",
                    post_no=post_no,
                    username=username,
                )
                return {"status": "private"}
            if not activity.threshold_reached:
                detail = (
                    f"{settings.AUTO_APPROVAL_REQUIRED_GALLERY} 활동량 "
                    f"{activity.post_count}/{settings.AUTO_APPROVAL_MIN_POSTS}"
                )
                state.finish(post_no, "rejected", detail, wiki_username=username)
                return {"status": "rejected", "reason": "activity", "count": activity.post_count}

            try:
                state.reserve_binding(post_no, post.author_uid or "", username)
            except BindingConflict as exc:
                state.finish(post_no, "rejected", str(exc), wiki_username=username)
                _log(
                    f"1:1 바인딩 충돌: {exc}",
                    level="warn",
                    step="binding",
                    post_no=post_no,
                    username=username,
                )
                return {"status": "rejected", "reason": "binding"}

            if settings.AUTO_APPROVAL_DRY_RUN:
                detail = (
                    f"dry-run 승인 후보: {settings.AUTO_APPROVAL_REQUIRED_GALLERY} "
                    f"{activity.post_count}건"
                )
                state.finish(post_no, "dry_run", detail, wiki_username=username)
                _log(
                    detail,
                    step="dry_run",
                    post_no=post_no,
                    username=username,
                )
                return {"status": "dry_run", "username": username}

            result = WikiApprovalClient().remove_pending(
                username,
                reason=f"upza 자동가입 승인: 글 #{post_no}, data-uid={post.author_uid}",
            )
            detail = f"pending 제거 및 그룹 재검증 완료: {','.join(result.final_groups)}"
            state.finish(post_no, "approved", detail, wiki_username=result.username)
            _log(
                detail,
                step="approved",
                post_no=post_no,
                username=result.username,
            )
            return {"status": "approved", "username": result.username}

        except RegistrationDcError as exc:
            if not exc.retryable or record.attempts + 1 >= settings.AUTO_APPROVAL_MAX_RETRIES:
                state.finish(post_no, "failed", str(exc))
                _log(
                    f"디시 검증 최종 실패: {exc}",
                    level="error",
                    step="dc_failure",
                    post_no=post_no,
                )
                return {"status": "failed", "reason": str(exc)}
            delay = settings.AUTO_APPROVAL_RETRY_DELAY_SEC * max(1, record.attempts + 1)
            state.mark_retry(post_no, str(exc), delay)
            raise self.retry(exc=exc, countdown=delay) from exc
        except (WikiApprovalError, requests.RequestException) as exc:
            if record.attempts + 1 >= settings.AUTO_APPROVAL_MAX_RETRIES:
                state.finish(post_no, "failed", str(exc))
                _log(
                    f"MediaWiki 승인 최종 실패: {exc}",
                    level="error",
                    step="wiki_failure",
                    post_no=post_no,
                )
                return {"status": "failed", "reason": str(exc)}
            delay = settings.AUTO_APPROVAL_RETRY_DELAY_SEC * max(1, record.attempts + 1)
            state.mark_retry(post_no, str(exc), delay)
            raise self.retry(exc=exc, countdown=delay) from exc

    return tick_check, verify_post
