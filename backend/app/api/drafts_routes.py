"""임시저장(보관함) 엔드포인트 — 생성용/수정용 초안을 종류별로 따로 관리한다."""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse

from app.api.responses import error_response
from app.api.uploads import read_draft_representative_image, read_draft_uploaded_images
from app.core.config import settings
from app.schemas import DraftDetail, DraftListItem
from app.services.auth import require_approved_session
from app.storage.drafts import (
    DRAFT_TYPE_APPEND,
    DRAFT_TYPE_GENERATE,
    delete_draft,
    draft_detail,
    get_draft_for_session,
    get_image_file,
    list_drafts_for_session,
    save_append_draft,
    save_generate_draft,
)

router = APIRouter()

DRAFT_NOT_FOUND = ("DRAFT_NOT_FOUND", "임시저장 문서를 찾을 수 없습니다.")


@router.get("/drafts", response_model=list[DraftListItem])
async def list_user_drafts(
    session: dict = Depends(require_approved_session),
    draft_type: str | None = None,
):
    """로그인 사용자의 임시저장 목록을 반환한다. draft_type으로 종류별로 분리 조회한다."""
    return [DraftListItem(**item) for item in list_drafts_for_session(session, draft_type)]


@router.get("/drafts/{draft_id}", response_model=DraftDetail)
async def get_user_draft(draft_id: str, session: dict = Depends(require_approved_session)):
    """임시저장 한 건의 상세 정보를 반환한다. 소유자와 관리자만 조회 가능하다."""
    draft = get_draft_for_session(session, draft_id)
    if not draft:
        return error_response(404, *DRAFT_NOT_FOUND)
    return DraftDetail(**draft_detail(draft))


@router.post("/drafts", response_model=DraftDetail)
async def save_user_draft(
    session: dict = Depends(require_approved_session),
    draft_id: str | None = Form(None),
    draft_type: str = Form(DRAFT_TYPE_GENERATE),
    template_name: str = Form(""),
    template_custom: str = Form(""),
    page_title: str = Form(""),
    text: str = Form(""),
    instruction: str = Form(""),
    label: str = Form(""),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """생성/수정 폼을 임시저장한다. 종류(draft_type)별로 별개 관리되며 이미지는 서버에 보관된다."""
    has_content = page_title.strip() or text.strip() or any(img.filename for img in images)
    has_representative = representative_image is not None and representative_image.filename
    if not has_content and not has_representative and not draft_id:
        return error_response(400, "EMPTY_DRAFT", "저장할 내용이 없습니다.")

    images_data, code, message = await read_draft_uploaded_images(images)
    if code:
        return error_response(400, code, message)

    representative_data, rep_code, rep_message = await read_draft_representative_image(
        representative_image
    )
    if rep_code:
        return error_response(400, rep_code, rep_message)

    # 두 종류가 공통으로 저장하는 값 — 차이는 instruction / template_* 뿐이다
    shared_fields = {
        "draft_id": (draft_id or "").strip() or None,
        "page_title": page_title.strip(),
        "text": text,
        "label": label.strip(),
        "ai_images": images_data or [],
        "representative_image": representative_data,
    }

    try:
        if draft_type == DRAFT_TYPE_APPEND:
            saved = save_append_draft(session, instruction=instruction, **shared_fields)
        else:
            saved = save_generate_draft(
                session,
                template_name=template_name.strip(),
                template_custom=template_custom.strip(),
                **shared_fields,
            )
    except LookupError:
        return error_response(404, *DRAFT_NOT_FOUND)
    except ValueError as exc:
        if str(exc) != "draft_limit_reached":
            raise
        return error_response(
            400,
            "DRAFT_LIMIT_REACHED",
            f"임시저장은 최대 {settings.DRAFT_MAX_PER_USER}개까지 보관할 수 있습니다.",
        )

    return DraftDetail(**saved)


@router.get("/drafts/{draft_id}/images/{image_id}")
async def get_user_draft_image(
    draft_id: str,
    image_id: str,
    session: dict = Depends(require_approved_session),
):
    """임시저장 이미지를 반환한다. 소유자와 관리자만 조회 가능하다."""
    found = get_image_file(session, draft_id, image_id)
    if not found:
        return error_response(404, "DRAFT_IMAGE_NOT_FOUND", "임시저장 이미지를 찾을 수 없습니다.")
    path, mime = found
    return FileResponse(path, media_type=mime)


@router.delete("/drafts/{draft_id}")
async def delete_user_draft(draft_id: str, session: dict = Depends(require_approved_session)):
    """임시저장 문서를 삭제한다."""
    if not delete_draft(session, draft_id):
        return error_response(404, *DRAFT_NOT_FOUND)
    return {"ok": True, "draft_id": draft_id}
