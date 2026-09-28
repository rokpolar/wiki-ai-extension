"""문서 작업 요청 — 새 문서 생성, 기존 문서 수정, 디시 글 가져오기.

세 엔드포인트 모두 "입력 검증 → 이미지 읽기 → 작업 등록" 순서다.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.api.uploads import has_file, named_uploads, read_images
from app.core.config import settings
from app.core.errors import ApiError
from app.integrations.dcinside import InvalidDcUrlError, parse_dc_url
from app.schemas import DcImportRequest, GenerateResponse
from app.services.auth import require_admin, require_approved_session
from app.services.jobs import enqueue_job
from app.tasks.documents import JOB_APPEND, JOB_DCIMPORT, JOB_GENERATE

router = APIRouter(prefix="/api", tags=["documents"])


def _require(value: str, code: str, message: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ApiError(400, code, message)
    return value


def _check_length(text: str, limit: int) -> None:
    if len(text) > limit:
        raise ApiError(
            400,
            "TEXT_TOO_LONG",
            f"텍스트는 최대 {limit:,}자까지 입력할 수 있습니다. (현재 {len(text):,}자)",
        )


@router.post("/generate", response_model=GenerateResponse)
def generate_document(
    session: dict = Depends(require_approved_session),
    text: str = Form(default=""),
    template_name: str = Form(...),
    page_title: str = Form(...),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """입력과 틀로 새 위키 문서 생성 작업을 큐에 넣는다."""
    if not text.strip() and not named_uploads(images):
        raise ApiError(400, "NO_INPUT", "텍스트 또는 AI 전송 이미지 중 하나 이상이 필요합니다.")
    _check_length(text, settings.MAX_TEXT_LENGTH)
    template_name = _require(template_name, "EMPTY_TEMPLATE", "틀을 선택해야 합니다.")
    page_title = _require(page_title, "EMPTY_PAGE_TITLE", "문서 제목은 비어 있을 수 없습니다.")

    images_data, representative = read_images(images, representative_image, as_base64=True)
    return enqueue_job(
        session,
        JOB_GENERATE,
        text=text,
        template_name=template_name,
        page_title=page_title,
        images=images_data,
        representative_image=representative,
    )


@router.post("/append", response_model=GenerateResponse)
def append_to_document(
    session: dict = Depends(require_approved_session),
    page_title: str = Form(...),
    text: str = Form(default=""),
    instruction: str = Form(default=""),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """기존 위키 문서를 AI로 편집하는 작업을 큐에 넣는다."""
    page_title = _require(page_title, "EMPTY_PAGE_TITLE", "문서 제목은 비어 있을 수 없습니다.")
    if not (
        text.strip()
        or named_uploads(images)
        or has_file(representative_image)
        or instruction.strip()
    ):
        raise ApiError(
            400, "NO_INPUT", "추가할 텍스트, 이미지, 지시사항 중 하나 이상이 필요합니다."
        )
    _check_length(text, settings.MAX_APPEND_TEXT_LENGTH)

    images_data, representative = read_images(images, representative_image, as_base64=True)
    return enqueue_job(
        session,
        JOB_APPEND,
        page_title=page_title,
        text=text,
        instruction=instruction.strip() or None,
        images=images_data,
        representative_image=representative,
    )


@router.post("/dcimport", response_model=GenerateResponse)
def import_dcinside_post(body: DcImportRequest, session: dict = Depends(require_admin)):
    """디시 글 URL로 위키 문서 생성 작업을 큐에 넣는다 (운영자 전용)."""
    try:
        parse_dc_url(body.url)
    except InvalidDcUrlError as exc:
        raise ApiError(400, exc.code, str(exc)) from exc
    template_name = _require(
        body.template_name, "EMPTY_TEMPLATE", "디시 가져오기에는 틀을 지정해야 합니다."
    )
    page_title = _require(
        body.page_title, "EMPTY_PAGE_TITLE", "디시 가져오기에는 위키 문서 제목을 지정해야 합니다."
    )
    return enqueue_job(
        session,
        JOB_DCIMPORT,
        url=body.url.strip(),
        instruction=(body.instruction or "").strip() or None,
        page_title=page_title,
        template_name=template_name,
    )
