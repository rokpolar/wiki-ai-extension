"""임시저장(보관함) — 생성용/수정용 초안을 종류별로 따로 관리한다."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse

from app.api.uploads import has_file, named_uploads, read_images
from app.core.config import settings
from app.core.errors import ApiError
from app.schemas import DraftDetail, DraftListItem
from app.services.auth import require_approved_session
from app.storage import drafts as store

router = APIRouter(prefix="/api/drafts", tags=["drafts"])


def _draft_or_404(draft_id: str, session: dict) -> dict:
    draft = store.get_accessible_draft(
        draft_id, username=session["username"], is_admin=session.get("is_admin", False)
    )
    if not draft:
        raise ApiError(404, "DRAFT_NOT_FOUND", "임시저장 문서를 찾을 수 없습니다.")
    return draft


@router.get("", response_model=list[DraftListItem])
def list_user_drafts(
    session: dict = Depends(require_approved_session), draft_type: str | None = None
):
    return store.list_user_drafts(session["username"], draft_type)


@router.get("/{draft_id}", response_model=DraftDetail)
def get_user_draft(draft_id: str, session: dict = Depends(require_approved_session)):
    return store.draft_detail(_draft_or_404(draft_id, session))


@router.post("", response_model=DraftDetail)
def save_user_draft(
    session: dict = Depends(require_approved_session),
    draft_id: str = Form(""),
    draft_type: str = Form(store.DRAFT_TYPE_GENERATE),
    template_name: str = Form(""),
    template_custom: str = Form(""),
    page_title: str = Form(""),
    text: str = Form(""),
    instruction: str = Form(""),
    label: str = Form(""),
    images: list[UploadFile] = File(default=[]),
    representative_image: UploadFile | None = File(None),
):
    """생성/수정 폼을 임시저장한다. 이미지는 서버에 원본으로 보관한다."""
    if draft_type not in store.DRAFT_TYPES:
        raise ApiError(400, "INVALID_DRAFT_TYPE", "알 수 없는 임시저장 종류입니다.")
    draft_id = draft_id.strip()
    has_content = (
        page_title.strip()
        or text.strip()
        or named_uploads(images)
        or has_file(representative_image)
    )
    if not has_content and not draft_id:
        raise ApiError(400, "EMPTY_DRAFT", "저장할 내용이 없습니다.")

    images_data, representative = read_images(images, representative_image, as_base64=False)
    fields = {"page_title": page_title.strip(), "text": text, "label": label.strip()}
    if draft_type == store.DRAFT_TYPE_APPEND:
        fields["instruction"] = instruction
    else:
        fields.update(template_name=template_name.strip(), template_custom=template_custom.strip())

    try:
        return store.save_draft(
            username=session["username"],
            is_admin=session.get("is_admin", False),
            draft_id=draft_id or None,
            draft_type=draft_type,
            fields=fields,
            ai_images=images_data,
            representative_image=representative,
        )
    except store.DraftNotFound as exc:
        raise ApiError(404, "DRAFT_NOT_FOUND", "임시저장 문서를 찾을 수 없습니다.") from exc
    except store.DraftLimitReached as exc:
        raise ApiError(
            400,
            "DRAFT_LIMIT_REACHED",
            f"임시저장은 최대 {settings.DRAFT_MAX_PER_USER}개까지 보관할 수 있습니다.",
        ) from exc


@router.get("/{draft_id}/images/{image_id}")
def get_user_draft_image(
    draft_id: str, image_id: str, session: dict = Depends(require_approved_session)
):
    found = store.get_image_file(_draft_or_404(draft_id, session), image_id)
    if not found:
        raise ApiError(404, "DRAFT_IMAGE_NOT_FOUND", "임시저장 이미지를 찾을 수 없습니다.")
    path, mime = found
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


@router.delete("/{draft_id}")
def delete_user_draft(draft_id: str, session: dict = Depends(require_approved_session)):
    store.delete_draft(_draft_or_404(draft_id, session))
    return {"ok": True, "draft_id": draft_id}
