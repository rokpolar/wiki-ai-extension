"""Direct tool registration."""

from __future__ import annotations

from typing import Literal

from app.core.async_io import run_sync
from app.documents import direct as direct_creation
from app.integrations.mediawiki import find_representative_image_param, get_template_data
from app.integrations.mediawiki.deletions import delete_page
from app.integrations.mediawiki.fileinfo import (
    infobox_references_file,
    normalize_file_name,
    verify_wiki_file,
)
from app.integrations.mediawiki.moves import move_page
from app.integrations.mediawiki.revisions import create_page, get_page_snapshot, update_page
from app.integrations.mediawiki.uploads import REPRESENTATIVE_IMAGE_PARAM_CANDIDATES
from app.mcp_server import context
from app.policy.validate import validate_draft
from app.products.linking import current_infobox
from app.products.templates import normalize_template_name
from app.products.wiki_inputs import allowed_template as _allowed_template
from app.products.wiki_inputs import required_title as _required_title


def register_tools(mcp):
    @mcp.tool(title="Delete SFFWiki page", annotations=context.WRITE_REPLACE)
    async def delete_wiki_page(
        page_title: str,
        expected_page_id: int,
        base_revision_id: int,
        reason: str,
        dry_run: bool = True,
    ) -> dict:
        """Delete one explicitly user-selected main-namespace page, not its links.

        Code changes, review, a move request, duplicate detection and held products
        do not authorize deletion. Read get_wiki_page for the exact title, page_id
        and revision_id first. Default dry_run=true checks without deleting.
        dry_run=false requires an explicit user deletion request and host write
        protection, OAuth wiki:write and the connected MediaWiki user's delete right.
        A redirect is deleted by its own ID, never by following its destination.
        No files, talk pages, subpages, Product IDs, local Records, Drafts, Work
        items or publication receipts are deleted. MediaWiki archives the deleted
        page history; restoration needs a separate authorized undelete operation.
        Revision checks are preflight only: action=delete has no atomic baserevid.
        Only deleted=true AND verified=true confirms deletion with a positive log ID
        and missing title/page ID. delete_outcome_unknown means inspect the title,
        page ID and deletion log; never retry blindly or report no changes.
        """
        session = await run_sync(context._write_session)
        return await run_sync(
            delete_page,
            page_title,
            expected_page_id=expected_page_id,
            base_revision_id=base_revision_id,
            reason=reason,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            dry_run=dry_run,
        )

    @mcp.tool(title="Move SFFWiki page", annotations=context.WRITE_REPLACE)
    async def move_wiki_page(
        page_title: str,
        new_title: str,
        expected_page_id: int,
        base_revision_id: int,
        reason: str,
        dry_run: bool = True,
    ) -> dict:
        """Rename one main-namespace article only on an explicit user move request.

        Default dry_run=true checks without moving. Read get_wiki_page first and
        pass its page_id and revision_id. Use dry_run=false only for the authorized
        exact old/new titles; host write-action protection applies. Requires
        wiki:write and live MediaWiki edit/move rights for the connected account.
        Leaves an old-title redirect and preserves article text and page identity.
        Rejects existing destinations (including redirects) and redirect sources.
        Does not move talk pages/subpages or update local Product IDs, Records,
        Drafts, Work items or publication receipts. Re-prepare pending edits.
        Revision/target checks are preflight, not an atomic concurrent-edit lock:
        MediaWiki move has no baserevid parameter. Only moved=true AND verified=true
        confirms success. move_outcome_unknown means inspect both titles, page ID
        and move log; never retry blindly or claim the move failed without writes.
        """
        session = await run_sync(context._write_session)
        return await run_sync(
            move_page,
            page_title,
            new_title,
            expected_page_id=expected_page_id,
            base_revision_id=base_revision_id,
            reason=reason,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            dry_run=dry_run,
        )

    @mcp.tool(
        title="Create SFFWiki page",
        annotations=context.WRITE_NEW,
        meta={"openai/fileParams": ["representative_image"]},
    )
    async def create_wiki_page(
        page_title: str,
        template_name: str,
        fields: dict[str, str],
        body_wikitext: str,
        edit_summary: str = "ChatGPT 문서 생성",
        representative_image: context.ChatGPTFile | None = None,
        existing_image_filename: str = "",
        image_policy: Literal["optional", "required"] = "optional",
        ctx: context.Context | None = None,
    ) -> dict:
        """Compatibility direct creation from infobox fields and MediaWiki wikitext.

        Web article writing uses prepare_document, validate_document and submit_document.
        Review saved Drafts through get_wiki_draft and their web management_url. Use this only
        for an explicitly requested direct write, never to publish a saved Draft or
        bypass its consent. This path does not complete any Draft or Work checkpoint.

        This tool does not call any external LLM. ChatGPT should first inspect TemplateData,
        draft the content, and call this tool only when the user intends to save it.
        Existing pages are never overwritten by this tool.

        Image sources are separate:
        - representative_image: a ChatGPT attachment; host write-action protection applies.
        - existing_image_filename: a file already on the wiki (name only, no URL, no [[File:]]).
        - External URLs are not accepted here. Use register_external_image and
          upload_image_candidate, then pass the returned filename as existing_image_filename.

        image_policy=required saves the page only when a representative image is verified on
        the wiki. Image validation/upload failures remain separate from host confirmation.
        """
        session = await run_sync(context._write_session)
        title = _required_title(page_title)
        template = _allowed_template(template_name)
        return await direct_creation.create_direct_page(
            session=session,
            title=title,
            template=template,
            fields=fields,
            body_wikitext=body_wikitext,
            edit_summary=edit_summary,
            representative_image=representative_image,
            existing_image_filename=existing_image_filename,
            image_policy=image_policy,
            ctx=ctx,
            read_template=get_template_data,
            read_page=get_page_snapshot,
            write_page=create_page,
            validate_content=validate_draft,
            snapshot_result=context._snapshot_dict,
            verify_file=verify_wiki_file,
        )

    @mcp.tool(title="Update SFFWiki page", annotations=context.WRITE_REPLACE)
    def update_wiki_page(
        page_title: str,
        base_revision_id: int,
        new_wikitext: str,
        edit_summary: str = "ChatGPT 문서 수정",
        representative_image_filename: str = "",
        template_name: str = "",
    ) -> dict:
        """Compatibility direct edit using optimistic revision locking.

        Review saved Drafts through get_wiki_draft and their web management_url. Use this
        only for an explicitly requested direct edit or the authorized image-only
        workflow. It does not publish a saved Draft or complete Work checkpoints;
        any pending Draft based on the old revision becomes stale.

        base_revision_id must come from the latest get_wiki_page call. If another editor
        saved first, this tool rejects the write instead of silently overwriting their work.
        new_wikitext is the full page. Insert new facts into the matching section and keep
        the rest of the article. This tool saves the text exactly as given, so write MediaWiki syntax.
        To add a representative photo, pass representative_image_filename and template_name:
        the server inserts only into an empty photo field, preserves existing photos, checks
        the file before saving, and rereads and verifies the resulting infobox after saving.
        Include an uploaded filename in the infobox photo field only when that field is empty.
        Preserve all other article text as supplied.
        """
        session = context._write_session()
        current = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        template_name = normalize_template_name(template_name).replace("_", " ")
        image_name = None
        image_param = None
        if representative_image_filename:
            image_name = normalize_file_name(representative_image_filename)
            if not image_name or not template_name:
                raise ValueError("검증된 위키 파일명과 template_name이 필요합니다.")
            if current.revision_id != base_revision_id:
                raise ValueError("편집 충돌: 최신 revision을 다시 읽으세요.")
            checked = verify_wiki_file(image_name)
            if checked["status"] != "verified":
                return {"saved": False, "error_code": "verification_failed"}
            image_param = find_representative_image_param(get_template_data(template_name))
            old_fields = current_infobox(current.wikitext, template_name)
            if any(
                old_fields.get(key) for key in (*REPRESENTATIVE_IMAGE_PARAM_CANDIDATES, image_param)
            ):
                return {"saved": False, "error_code": "existing_image_preserved"}
            from app.images.photo_acquisition import apply_photo_field, same_non_photo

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
            template_name=template_name or None,
            image_param=image_param,
            mode="edit",
            base_wikitext=current.wikitext,
        )
        if not validation["ok"]:
            return {"saved": False, "page_title": page_title.strip(), "validation": validation}
        snapshot = update_page(
            page_title.strip(),
            new_wikitext,
            base_revision_id=base_revision_id,
            summary=edit_summary.strip() or "ChatGPT 문서 수정",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        if image_name:
            checked = verify_wiki_file(image_name)
            final = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
            referenced = infobox_references_file(
                final.wikitext, template_name, image_param, image_name
            )
            return {
                **context._snapshot_dict(final),
                "saved": True,
                "validation": validation,
                "status": "verified"
                if checked["status"] == "verified" and referenced
                else "failed",
                "image_verified": checked["status"] == "verified" and referenced,
                "infobox_image_referenced": referenced,
                "error_code": None
                if checked["status"] == "verified" and referenced
                else "verification_failed",
            }
        return {**context._snapshot_dict(snapshot), "saved": True, "validation": validation}
