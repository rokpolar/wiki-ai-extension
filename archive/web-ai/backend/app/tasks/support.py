"""문서 작업(Celery) 공통 플러밍 — 예외 로깅, 재시도 대기 계산, 결과 조립."""

from __future__ import annotations

from contextlib import contextmanager

import requests
from celery.exceptions import SoftTimeLimitExceeded

from app.core.config import settings
from app.integrations.mediawiki import (
    PageConflictError,
    WikiPermissionError,
    WikiUnavailableError,
    find_representative_image_param,
    upload_representative_image,
)
from app.storage.jobs import get_queue_id_for_task
from app.tasks.progress import TaskProgress

NEW_PAGE_DRAFT_MESSAGE = (
    "초안 생성 완료 — 위키 저장은 허용된 사용자가 로그인 후 직접 수행해야 합니다"
)
EDIT_PAGE_DRAFT_MESSAGE = "초안 생성 완료 — 위키 편집 화면에서 검토 후 저장하세요"

# Celery가 자동으로 재시도하는 일시적 오류 (OpenRouter·위키 네트워크 오류, 429 등)
RETRYABLE_ERRORS = (requests.RequestException, WikiUnavailableError)

# 업로드 단계에서 나는 예외 → 로그를 남길 진행 단계
UPLOAD_FAILURE_STEPS: dict = {(PageConflictError, WikiPermissionError): "wiki_upload"}


def compute_retry_countdown(exc: BaseException) -> int:
    """기본 재시도 대기와 응답의 Retry-After 중 더 긴 값(초)."""
    countdown = settings.OPENROUTER_RETRY_DELAY_SEC
    response = getattr(exc, "response", None)
    retry_after = response.headers.get("Retry-After") if response is not None else None
    if not retry_after:
        return countdown
    try:
        return max(countdown, int(float(retry_after)))
    except ValueError:
        return countdown


def _failure_step(exc: BaseException, steps_by_error: dict) -> str:
    for error_types, step in steps_by_error.items():
        if isinstance(exc, error_types):
            return step
    return "error"


@contextmanager
def failure_logging(progress: TaskProgress, *, retry_step: str, steps_by_error: dict):
    """태스크 본문의 예외를 알맞은 단계로 로그한 뒤 그대로 다시 발생시킨다.

    - 일시적 오류(RETRYABLE_ERRORS): retry_step 단계에 오류와 재시도 예정 로그(재시도 자체는 Celery가 한다).
    - 소프트 타임아웃: 'timeout' 단계.
    - 그 외: steps_by_error에서 찾은 단계, 없으면 'error' 단계.
    """
    try:
        yield
    except RETRYABLE_ERRORS as exc:
        progress.log_error(exc, step=retry_step)
        if progress.retry_count < progress.max_retries:
            progress.log_retry(exc, step=retry_step, countdown=compute_retry_countdown(exc))
        raise
    except SoftTimeLimitExceeded as exc:
        progress.log_error(exc, step="timeout")
        raise
    except Exception as exc:
        progress.log_error(exc, step=_failure_step(exc, steps_by_error))
        raise


def init_task_context(progress: TaskProgress, job_type: str, wiki_username: str | None) -> None:
    """운영자 로그·통계에 쓰는 작업 컨텍스트(사용자·queue ID·작업 종류)를 설정한다."""
    progress.set_context(
        username=wiki_username,
        queue_id=get_queue_id_for_task(progress.task_id),
        job_type=job_type,
    )


def describe_inputs(
    text: str,
    images: list[dict] | None,
    representative_image: dict | None = None,
    instruction: str | None = None,
    *,
    image_label: str = "이미지",
) -> str:
    """'입력: 텍스트 N자, 이미지 N장, ...' 형태의 진행 로그 문구."""
    parts = [f"텍스트 {len(text)}자", f"{image_label} {len(images or [])}장"]
    if representative_image:
        parts.append("대표 이미지 1장")
    if instruction_length := len((instruction or "").strip()):
        parts.append(f"지시사항 {instruction_length}자")
    return "입력: " + ", ".join(parts)


def log_upload_outcome(progress: TaskProgress, upload_result: dict, *, draft_message: str) -> None:
    if upload_result.get("draft"):
        progress.log(draft_message, level="warn", step="wiki_upload")
    progress.log(f"완료 — {upload_result.get('url', '')}", step="done", level="success")


def upload_summary(upload_result: dict) -> dict:
    """세 작업의 반환값에 공통으로 들어가는 업로드 정보."""
    return {
        "status": "success",
        "page_title": upload_result["page_title"],
        "wikitext": upload_result["wikitext"],
        "url": upload_result["url"],
        "draft": upload_result.get("draft", False),
        "saved": upload_result.get("saved", False),
        "message": upload_result.get("message"),
    }


def upload_representative_for_template(
    progress: TaskProgress,
    image: dict,
    templatedata: dict | None,
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
    skip_note: str,
) -> tuple[str, str] | None:
    """대표 이미지를 올리고 (틀의 사진 필드, 파일명)을 반환한다.

    업로드하지 못했으면 None이다. 권한 오류는 경고만 남기고 작업을 계속한다.
    """
    image_param = find_representative_image_param(templatedata)
    progress.log(f"대표 이미지 업로드 중 — 틀 필드: {image_param}", step="wiki_upload")
    try:
        uploaded = upload_representative_image(
            image,
            page_title=page_title,
            task_id=task_id,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
        )
    except WikiPermissionError as exc:
        progress.log(f"{exc} — {skip_note}", level="warn", step="wiki_upload")
        return None
    return (image_param, uploaded) if uploaded else None
