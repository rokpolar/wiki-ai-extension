"""Celery 태스크 공통 플러밍 — 예외 로깅, 진행 로그 문구, 결과 조립.

worker.py의 세 작업(문서 생성·디시 import·문서 수정)이 같은 방식으로 처리하는
부분만 모아 둔 모듈이다. 작업 흐름 자체는 worker.py에 있다.
"""

from contextlib import contextmanager

import requests
from celery.exceptions import SoftTimeLimitExceeded

from app.core.config import settings
from app.integrations.mediawiki import PageConflictError, upload_representative_image
from app.storage.job_queue import get_queue_id_for_task
from app.tasks.progress import TaskProgress

MOCK_UPLOAD_MESSAGE = "Mock 모드 — 실제 위키 업로드 생략"
NEW_PAGE_DRAFT_MESSAGE = (
    "초안 생성 완료 — 위키 저장은 허용된 사용자가 로그인 후 직접 수행해야 합니다"
)
EDIT_PAGE_DRAFT_MESSAGE = "초안 생성 완료 — 위키 편집 화면에서 검토 후 저장하세요"

# 업로드 단계에서 나는 예외 → 로그를 남길 진행 단계
UPLOAD_FAILURE_STEPS = {
    PageConflictError: "wiki_upload",
    PermissionError: "wiki_upload",
}


def compute_retry_countdown(exc: Exception) -> int:
    """Celery 기본 대기 시간과 Retry-After 헤더 중 더 긴 값을 재시도 대기(초)로 쓴다."""
    countdown = settings.OPENROUTER_RETRY_DELAY_SEC
    response = getattr(exc, "response", None)
    if response is None:
        return countdown

    retry_after = response.headers.get("Retry-After")
    if not retry_after:
        return countdown
    try:
        return max(countdown, int(float(retry_after)))
    except ValueError:
        return countdown


def _failure_step(exc: BaseException, steps_by_error: dict) -> str:
    """예외 종류에 대응하는 진행 단계 이름을 찾는다. 매칭되는 것이 없으면 'error'."""
    for error_types, step in steps_by_error.items():
        if isinstance(exc, error_types):
            return step
    return "error"


@contextmanager
def failure_logging(progress: TaskProgress, *, retry_step: str, steps_by_error: dict):
    """태스크 본문의 예외를 알맞은 단계로 로그한 뒤 그대로 다시 발생시킨다.

    - requests 오류: retry_step 단계에 오류와 재시도 예정 로그를 남긴다(재시도는 Celery가 한다).
    - 소프트 타임아웃: 'timeout' 단계로 남긴다.
    - 그 외: steps_by_error에서 찾은 단계, 없으면 'error' 단계로 남긴다.
    """
    try:
        yield
    except requests.RequestException as exc:
        progress.log_error(exc, step=retry_step)
        progress.log_retry(exc, step=retry_step, countdown=compute_retry_countdown(exc))
        raise
    except SoftTimeLimitExceeded as exc:
        progress.log_error(exc, step="timeout")
        raise
    except Exception as exc:
        progress.log_error(exc, step=_failure_step(exc, steps_by_error))
        raise


def init_task_context(progress: TaskProgress, job_type: str, wiki_username: str | None) -> None:
    """운영자 로그·통계에 쓰이는 작업 컨텍스트(사용자·큐 ID·작업 종류)를 설정한다."""
    queue_id = get_queue_id_for_task(progress.task_id)
    progress.set_context(username=wiki_username, queue_id=queue_id, job_type=job_type)


def describe_inputs(
    text: str,
    images: list[dict] | None,
    representative_image: dict | None = None,
    instruction: str | None = None,
    *,
    image_label: str = "이미지",
) -> str:
    """'입력: 텍스트 N자, 이미지 N장, ...' 형태의 진행 로그 문구를 만든다."""
    parts = [f"텍스트 {len(text)}자", f"{image_label} {len(images or [])}장"]
    if representative_image:
        parts.append("대표 이미지 1장")
    if instruction_length := len((instruction or "").strip()):
        parts.append(f"지시사항 {instruction_length}자")
    return "입력: " + ", ".join(parts)


def log_upload_outcome(progress: TaskProgress, upload_result: dict, *, draft_message: str) -> None:
    """업로드 결과가 mock인지 초안인지 안내하고 완료 로그를 남긴다."""
    if upload_result.get("mock"):
        progress.log(MOCK_UPLOAD_MESSAGE, level="warn", step="wiki_upload")
    elif upload_result.get("draft"):
        progress.log(draft_message, level="warn", step="wiki_upload")
    progress.log(f"완료 — {upload_result.get('url', '')}", step="done", level="success")


def upload_summary(upload_result: dict) -> dict:
    """세 작업의 반환값에 공통으로 들어가는 업로드 정보를 추려낸다."""
    return {
        "status": "success",
        "page_title": upload_result["page_title"],
        "wikitext": upload_result["wikitext"],
        "url": upload_result["url"],
        "mock": upload_result.get("mock", False),
        "draft": upload_result.get("draft", False),
        "saved": upload_result.get("saved", False),
        "message": upload_result.get("message"),
    }


def upload_representative_or_warn(
    progress: TaskProgress,
    image: dict,
    *,
    page_title: str,
    task_id: str,
    wiki_cookies: dict | None,
    wiki_username: str | None,
    skip_note: str,
) -> str | None:
    """대표 이미지를 업로드해 파일명을 반환한다. 권한 오류면 경고만 남기고 None."""
    try:
        return upload_representative_image(
            image,
            page_title=page_title,
            task_id=task_id,
            wiki_cookies=wiki_cookies,
            wiki_username=wiki_username,
        )
    except PermissionError as exc:
        progress.log(f"{exc} — {skip_note}", level="warn", step="wiki_upload")
        return None
