"""Direct writes outside the document workflow: only the image-only photo insert remains."""

from app.images.photo_field import apply_photo_field, same_non_photo
from app.integrations.mediawiki import find_representative_image_param, get_template_data
from app.integrations.mediawiki.fileinfo import (
    infobox_references_file,
    normalize_file_name,
    verify_wiki_file,
)
from app.integrations.mediawiki.revisions import get_page_snapshot, update_page
from app.integrations.mediawiki.uploads import REPRESENTATIVE_IMAGE_PARAM_CANDIDATES
from app.policy.validate import validate_draft
from app.products.linking import current_infobox
from app.products.templates import normalize_template_name

WORKFLOW_TOOLS = ["prepare_document", "validate_document", "submit_document"]


def workflow_required(page_title):
    """Answer a retired direct text write without touching the wiki, drafts or files."""
    return {
        "outcome": "blocked",
        "saved": False,
        "published": False,
        "page_title": (page_title or "").strip(),
        "error_code": "document_workflow_required",
        "required_tools": WORKFLOW_TOOLS,
        "next_action": "Write the article with prepare_document, validate_document and "
        "submit_document. Direct text writes are retired.",
    }


def update_image_only(
    *,
    session,
    page_title,
    base_revision_id,
    new_wikitext,
    edit_summary,
    image_filename,
    template_name,
    snapshot_result,
):
    """Insert a verified file into an empty infobox photo field; reject any other change."""
    current = get_page_snapshot(page_title, wiki_cookies=session.wiki_cookies)
    template_name = normalize_template_name(template_name).replace("_", " ")
    image_name = normalize_file_name(image_filename)
    if not image_name or not template_name:
        raise ValueError("검증된 위키 파일명과 template_name이 필요합니다.")
    if current.revision_id != base_revision_id:
        raise ValueError("편집 충돌: 최신 revision을 다시 읽으세요.")
    checked = verify_wiki_file(image_name)
    if checked["status"] != "verified":
        return {"saved": False, "error_code": "verification_failed"}
    image_param = find_representative_image_param(get_template_data(template_name))
    old_fields = current_infobox(current.wikitext, template_name)
    if any(old_fields.get(key) for key in (*REPRESENTATIVE_IMAGE_PARAM_CANDIDATES, image_param)):
        return {"saved": False, "error_code": "existing_image_preserved"}
    if not same_non_photo(current.wikitext, new_wikitext):
        return {"saved": False, "error_code": "article_body_not_preserved"}
    try:
        applied = apply_photo_field(current.wikitext, image_name)
    except ValueError as exc:
        raise ValueError("대표 이미지를 넣을 인포박스가 없습니다.") from exc
    if not same_non_photo(current.wikitext, applied["wikitext"]):
        return {"saved": False, "error_code": "article_body_not_preserved"}
    new_wikitext = applied["wikitext"]
    validation = validate_draft(
        new_wikitext,
        template_name=template_name,
        image_param=image_param,
        mode="edit",
        base_wikitext=current.wikitext,
    )
    if not validation["ok"]:
        return {"saved": False, "page_title": page_title, "validation": validation}
    update_page(
        page_title,
        new_wikitext,
        base_revision_id=base_revision_id,
        summary=edit_summary.strip() or "ChatGPT 문서 수정",
        wiki_cookies=session.wiki_cookies,
        wiki_username=session.username,
    )
    checked = verify_wiki_file(image_name)
    final = get_page_snapshot(page_title, wiki_cookies=session.wiki_cookies)
    referenced = infobox_references_file(final.wikitext, template_name, image_param, image_name)
    verified = checked["status"] == "verified" and referenced
    return {
        **snapshot_result(final),
        "saved": True,
        "validation": validation,
        "status": "verified" if verified else "failed",
        "image_verified": verified,
        "infobox_image_referenced": referenced,
        "error_code": None if verified else "verification_failed",
    }
