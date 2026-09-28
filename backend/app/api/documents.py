"""문서 작업 요청 엔드포인트 — 새 문서 생성, 기존 문서 수정, 디시 import.

세 엔드포인트 모두 "입력 검증 → 이미지 읽기 → dispatch()로 큐 등록" 순서로 진행된다.
검증 규칙만 각자 다르고 큐 등록 방식은 api.dispatch가 공통으로 담당한다.
"""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse

from app.api.dispatch import check_template_allowed, dispatch
from app.api.responses import error_response, serve_html
from app.api.uploads import read_representative_image, read_uploaded_images
from app.core.config import settings
from app.integrations.dcinside.errors import InvalidDcUrlError
from app.integrations.dcinside.url_validator import parse_dc_url
from app.schemas import DcImportRequest, ErrorResponse, GenerateResponse
from app.services.auth import require_approved_session, require_queue_admin

router = APIRouter()

DISPATCH_RESPONSES = {400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}}


def _has_upload(upload: UploadFile | None) -> bool:
    """실제로 파일이 담긴 업로드인지 확인한다 (빈 multipart 항목 제외)."""
    return upload is not None and bool(upload.filename)


def _named_images(images: list[UploadFile]) -> list[UploadFile]:
    """파일명이 있는 업로드만 남긴다."""
    return [image for image in images if image.filename]


def _text_too_long(text: str, limit: int) -> JSONResponse | None:
    """텍스트가 길이 제한을 넘으면 400 오류 응답을 반환한다."""
    if len(text) <= limit:
        return None
    return error_response(
        400,
        "TEXT_TOO_LONG",
        f"텍스트는 최대 {limit:,}자까지 입력할 수 있습니다. (현재 {len(text):,}자)",
    )


async def _read_images(
    images: list[UploadFile],
    representative_image: UploadFile | None,
) -> tuple[list | None, dict | None, JSONResponse | None]:
    """AI 전송 이미지와 대표 이미지를 읽어 (images, representative, 오류응답) 을 반환한다."""
    images_data, code, message = await read_uploaded_images(images)
    if code:
        return None, None, error_response(400, code, message)

    representative_data, rep_code, rep_message = await read_representative_image(
        representative_image
    )
    if rep_code:
        return None, None, error_response(400, rep_code, rep_message)

    return images_data, representative_data, None


@router.get("/dcimport")
async def serve_dcimport_ui():
    """디시인사이드 가져오기 UI HTML을 제공한다."""
    return serve_html("dcimport.html")


@router.post("/import/dcinside", response_model=GenerateResponse, responses=DISPATCH_RESPONSES)
async def import_dcinside_post(
    body: DcImportRequest,
    session: dict = Depends(require_queue_admin),
):
    """디시 글 URL을 받아 위키 문서 생성 작업을 큐에 넣는다. (운영자 전용)"""
    try:
        parse_dc_url(body.url)
    except InvalidDcUrlError as exc:
        return error_response(400, exc.code, str(exc))

    template_name = (body.template_name or "").strip()
    page_title = (body.page_title or "").strip()
    if not template_name:
        return error_response(400, "EMPTY_TEMPLATE", "디시 import에는 틀을 지정해야 합니다.")
    if not page_title:
        return error_response(
            400, "EMPTY_PAGE_TITLE", "디시 import에는 위키 문서 제목을 지정해야 합니다."
        )
    if err := check_template_allowed(template_name):
        return err

    return dispatch(
        session,
        "dcimport",
        url=body.url.strip(),
        instruction=body.instruction,
        page_title=page_title,
        template_name=template_name,
    )


@router.get("/append")
async def serve_append_ui():
    """문서 추가 UI HTML을 제공한다."""
    return serve_html("append.html")


@router.post("/append", response_model=GenerateResponse, responses=DISPATCH_RESPONSES)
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
        return error_response(400, "EMPTY_PAGE_TITLE", "page_title은 비어 있을 수 없습니다.")

    has_any_input = (
        text.strip()
        or _named_images(images)
        or _has_upload(representative_image)
        or (instruction or "").strip()
    )
    if not has_any_input:
        return error_response(
            400,
            "NO_INPUT",
            "추가할 텍스트, 이미지, 지시사항 중 하나 이상이 필요합니다.",
        )
    if err := _text_too_long(text, settings.MAX_APPEND_TEXT_LENGTH):
        return err

    images_data, representative_data, err = await _read_images(images, representative_image)
    if err:
        return err

    return dispatch(
        session,
        "append",
        page_title=page_title.strip(),
        text=text,
        instruction=instruction,
        images=images_data,
        representative_image=representative_data,
    )


@router.post("/generate", response_model=GenerateResponse, responses=DISPATCH_RESPONSES)
async def generate_document(
    session: dict = Depends(require_approved_session),
    text: str = Form(default=""),
    template_name: str = Form(...),
    page_title: str = Form(...),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """입력과 템플릿으로 새 위키 문서 생성 작업을 큐에 넣는다."""
    if not text.strip() and not _named_images(images):
        return error_response(
            400, "NO_INPUT", "텍스트 또는 AI 전송 이미지 중 하나 이상이 필요합니다."
        )
    if text.strip():
        if err := _text_too_long(text, settings.MAX_TEXT_LENGTH):
            return err
    if not template_name.strip():
        return error_response(400, "EMPTY_TEMPLATE", "template_name은 비어 있을 수 없습니다.")
    if not (page_title and page_title.strip()):
        return error_response(400, "EMPTY_PAGE_TITLE", "page_title은 비어 있을 수 없습니다.")

    images_data, representative_data, err = await _read_images(images, representative_image)
    if err:
        return err

    return dispatch(
        session,
        "generate",
        text=text,
        template_name=template_name,
        page_title=(page_title or "").strip(),
        images=images_data,
        representative_image=representative_data,
    )
