"""Direct creation workflow; tool registration and OAuth ownership remain at the boundary."""

from mcp.server.mcpserver.exceptions import ToolError

import app.images.candidates_store as candidate_store
from app.core.async_io import run_sync
from app.images import flow as photo_flow
from app.integrations.mediawiki import find_representative_image_param
from app.integrations.mediawiki.fileinfo import infobox_references_file, normalize_file_name
from app.wikitext.template_fields import filter_ai_fields
from app.wikitext.wikitext import generate_wikitext

UPLOAD_TASK_ID = "chatgpt-plugin"


async def create_direct_page(
    *,
    session,
    title,
    template,
    fields,
    body_wikitext,
    edit_summary,
    representative_image,
    existing_image_filename,
    image_policy,
    ctx,
    read_template,
    read_page,
    write_page,
    validate_content,
    snapshot_result,
    verify_file,
):
    templatedata = await run_sync(read_template, template)
    clean_fields = filter_ai_fields(fields or {}, templatedata)
    image_param = find_representative_image_param(templatedata)
    if image_param in clean_fields:
        given = normalize_file_name(clean_fields[image_param])
        if not given:
            raise ValueError(
                f"'{image_param}' 칸에는 위키 파일명만 넣을 수 있습니다. URL이나 [[파일:]] 문법은 안 됩니다."
            )
        clean_fields[image_param] = given

    pre_validation = await run_sync(
        validate_content,
        generate_wikitext(template, clean_fields, body_wikitext.strip()),
        template_name=template,
        image_param=image_param,
        templatedata=templatedata,
        fields=fields or {},
    )
    if not pre_validation["ok"]:
        return {"saved": False, "page_title": title, "validation": pre_validation}

    # Finish checks that can fail before upload; an existing page must not cause any file uploads.
    if (await run_sync(read_page, title, wiki_cookies=session.wiki_cookies)).exists:
        raise ToolError(
            f"문서 '{title}'가 이미 있습니다. 기존 문서는 get_wiki_page와 "
            "update_wiki_page로 수정하세요."
        )

    image_reports: list[dict] = []
    existing = existing_image_filename.strip()
    representative_name: str | None = None
    if existing:
        checked = await run_sync(verify_file, existing)
        image_reports.append({"source": "wiki_file", **checked})
        if checked["status"] == "verified":
            representative_name = normalize_file_name(checked["filename"])

    attachments = [representative_image] if representative_image else []
    photo = photo_flow.decision("skip", correlation_id=None)
    if attachments:
        photo = await photo_flow.ask_photo_approval(
            ctx,
            owner=session.username,
            count=len(attachments),
            placement="대표 이미지로 사용합니다.",
        )

    def _not_saved(message: str) -> dict:
        return {
            "saved": False,
            "page_title": title,
            "photos_included": False,
            "photo_decision": photo["decision"],
            "error_code": photo["error_code"],
            "correlation_id": photo.get("correlation_id"),
            "images": image_reports,
            "message": message,
        }

    if (
        image_policy == "required"
        and not representative_name
        and photo["decision"] not in photo_flow.ALLOWED
    ):
        return _not_saved("대표 사진을 확인하지 못해 문서를 저장하지 않았습니다.")

    rep_payload = None
    if photo["decision"] in photo_flow.ALLOWED:
        if representative_image and not representative_name:
            rep_payload, rep_report = await run_sync(
                photo_flow.prepare_attachment, representative_image.model_dump()
            )
            if rep_payload is None:
                image_reports.append(rep_report)
        else:
            rep_report = None
        if image_policy == "required" and not representative_name and rep_payload is None:
            return _not_saved("대표 사진이 이미지 검사를 통과하지 못해 문서를 저장하지 않았습니다.")

    upload_kwargs = {
        "page_title": title,
        "task_id": UPLOAD_TASK_ID,
        "wiki_cookies": session.wiki_cookies,
        "wiki_username": session.username,
    }
    uploaded_files: list[str] = []
    if rep_payload is not None:
        result = await run_sync(
            photo_flow.upload_and_verify, rep_payload, rep_report, **upload_kwargs
        )
        image_reports.append(result)
        if result.get("filename"):
            uploaded_files.append(result["filename"])
        if result["status"] == "verified":
            representative_name = result["filename"]
        elif image_policy == "required":
            if uploaded_files:
                await run_sync(
                    candidate_store.record_orphan_upload,
                    session.username,
                    title,
                    uploaded_files,
                    "대표 사진 확인 실패로 문서 미생성",
                )
            return _not_saved("대표 사진이 위키에서 확인되지 않아 문서를 저장하지 않았습니다.")
    if representative_name:
        clean_fields[image_param] = representative_name
    body = body_wikitext.strip()
    wikitext = generate_wikitext(template, clean_fields, body)
    validation = await run_sync(
        validate_content,
        wikitext,
        template_name=template,
        image_param=image_param,
        templatedata=templatedata,
        fields=fields or {},
        image_status={"representative": representative_name},
    )
    if not validation["ok"]:
        if uploaded_files:
            await run_sync(
                candidate_store.record_orphan_upload,
                session.username,
                title,
                uploaded_files,
                "최종 검증 실패로 문서 미생성",
            )
        return {
            "saved": False,
            "page_title": title,
            "validation": validation,
            "images": image_reports,
        }
    from app.images.jobs import note_direct

    await run_sync(
        note_direct,
        session.username,
        title,
        representative_name,
        image_reports,
    )
    try:
        snapshot = await run_sync(
            write_page,
            title,
            wikitext,
            summary=edit_summary.strip() or "ChatGPT 문서 생성",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
    except Exception as exc:
        # File upload and article save are not one transaction. Retain files and record failures.
        if uploaded_files:
            await run_sync(
                candidate_store.record_orphan_upload,
                session.username,
                title,
                uploaded_files,
                str(exc),
            )
        raise
    reference_ok = (
        infobox_references_file(
            snapshot.wikitext or wikitext, template, image_param, representative_name
        )
        if representative_name
        else None
    )
    return {
        **snapshot_result(snapshot),
        "saved": True,
        "representative_image": representative_name,
        "images": image_reports,
        "infobox_image_referenced": reference_ok,
        "validation": validation,
        "photos_included": bool(representative_name),
        "photo_decision": photo["decision"],
        "error_code": photo["error_code"],
        "correlation_id": photo.get("correlation_id"),
    }
