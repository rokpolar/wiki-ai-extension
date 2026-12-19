"""Direct tool registration."""

from __future__ import annotations

from app.core.async_io import run_sync
from app.core.errors import ApiError
from app.documents import direct as direct_creation
from app.documents import reviews
from app.integrations.mediawiki.deletions import delete_page
from app.integrations.mediawiki.errors import ReviewPageError, WikiApiError
from app.integrations.mediawiki.moves import move_page
from app.mcp_server import context


def refusal(exc: Exception) -> dict:
    """A refused or failed direct write as a result the caller can read.

    The MCP library turns an uncaught exception into a bare "Error executing tool", which
    hides why a delete or move was refused. Expected refusals come back as data instead.
    """
    if isinstance(exc, ReviewPageError):
        code = exc.code
    elif isinstance(exc, PermissionError):
        # An expired wiki session, a missing write scope or a missing wiki right.
        code = "permission_denied"
    elif isinstance(exc, ApiError):
        code = exc.code.lower()  # wiki_unavailable, rate limits
    elif isinstance(exc, ValueError):
        code = "invalid_request"
    else:
        code = getattr(exc, "code", "") or "wiki_unavailable"
    return {
        "ok": False,
        "error_code": code,
        "message": str(exc),
        "transient": bool(getattr(exc, "transient", False))
        or (isinstance(exc, ApiError) and exc.status_code >= 429),
    }


REFUSED = (ValueError, WikiApiError, PermissionError, ApiError)
_REFUSED = REFUSED


def register_tools(mcp):
    @mcp.tool(title="Delete SFFWiki page", annotations=context.WRITE_REPLACE)
    async def delete_wiki_page(
        page_title: str,
        expected_page_id: int,
        base_revision_id: int,
        reason: str,
        dry_run: bool = True,
        delete_file_ids: list[int] | None = None,
    ) -> dict:
        """Delete one explicitly user-selected main-namespace page, not its links.

        Code changes, review, a move request, duplicate detection and held products
        do not authorize deletion. Read get_wiki_page for the exact title, page_id
        and revision_id first. Default dry_run=true checks without deleting.
        dry_run=false requires an explicit user deletion request and host write
        protection, OAuth wiki:write and the connected MediaWiki user's delete right.
        A redirect is deleted by its own ID, never by following its destination.
        A review page (제품/후기/...) can be deleted only by the account that created it.
        For a review (제품/후기/작성자), the dry run lists its photos in files, each with
        deletable and, if not, a reason. If any is deletable, ask the user whether to delete
        those photos together with the page. Only if they agree, pass the file_page_id of
        each photo they agreed to as delete_file_ids with dry_run=false; otherwise omit it
        and only the page is deleted. Photos uploaded by someone else, used or linked on
        another page, or unclear are never deleted. file_deletions reports each photo after
        the page: deleted true, false with a reason, or null when the outcome is unknown.
        Refusals return ok=false with error_code and message.
        Apart from those review photos, no files, talk pages, subpages, Product IDs, local
        Records, Drafts, Work
        items or publication receipts are deleted. MediaWiki archives the deleted
        page history; restoration needs a separate authorized undelete operation.
        Revision checks are preflight only: action=delete has no atomic baserevid.
        Only deleted=true AND verified=true confirms deletion with a positive log ID
        and missing title/page ID. delete_outcome_unknown means inspect the title,
        page ID and deletion log; never retry blindly or report no changes.
        """
        try:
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
                delete_file_ids=delete_file_ids,
            )
        except _REFUSED as exc:
            return refusal(exc)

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
        try:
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
        except _REFUSED as exc:
            return refusal(exc)

    @mcp.tool(
        title="Post a user's product review",
        annotations=context.WRITE_NEW,
        meta={"openai/fileParams": ["photos"]},
    )
    async def submit_review(
        product_title: str,
        review_text: str = "",
        setup: str = "",
        photos: list[context.ChatGPTFile] | None = None,
        source_url: str = "",
        dry_run: bool = False,
    ) -> dict:
        """Post a review page the user gave you: their text, with or without attached photos,
        or what they took from a post they link. Never write a review the user did not supply.

        When the user asks you to post, call this once with dry_run=false; do not show a draft
        and ask again. Use dry_run=true only when the user asks for a preview.
        review_text is the user's own text, kept as written: same words, order and line
        breaks. Do not rewrite, summarize, translate or add headings; fix only what would
        break the page. When the user gives a URL (DCinside, Reddit or another community)
        instead of text, read it with fetch_source_url, write its facts briefly in your own
        words without headings, and pass the URL as source_url; it is shown under == 출처 ==
        and the user is responsible for it. Never copy images from that page. Photos are
        optional; attached ones are uploaded as the user's own, the first as 대표 사진.
        setup is the optional 사용 구성 line. The server picks the title
        제품/후기/<connected username> (then "<name> 2", ...), sets 작성자 to that account and
        saves as that account. The product page must exist. A saved review is never edited by
        the AI afterwards. If the product page has no {{후기 목록}}, an == 후기 == section with
        it is appended; review_list reports already, added or failed.
        """
        session = await run_sync(context._write_session)
        try:
            return await run_sync(
                lambda: reviews.submit_review(
                    session=session,
                    product_title=product_title,
                    review_text=review_text,
                    setup=setup,
                    photos=[photo.model_dump() for photo in photos or []],
                    source_url=source_url,
                    dry_run=dry_run,
                )
            )
        except reviews.ReviewInputError as exc:
            return {"saved": False, "error_code": exc.error_code, "message": str(exc)}

    @mcp.tool(title="Set SFFWiki representative image", annotations=context.WRITE_REPLACE)
    def set_representative_image(
        page_title: str,
        base_revision_id: int,
        filename: str,
        template_name: str,
    ) -> dict:
        """Insert a verified wiki file into an empty infobox photo field.

        Read get_wiki_page first and pass its latest revision. The server reads the
        current text, preserves all other content and existing photos, and verifies
        the final file reference. For article text use prepare_document,
        validate_document and submit_document. This tool does not upload files.
        """
        try:
            session = context._write_session()
            return direct_creation.update_image_only(
                session=session,
                page_title=page_title.strip(),
                base_revision_id=base_revision_id,
                edit_summary="ChatGPT 대표 이미지 추가",
                image_filename=filename,
                template_name=template_name,
                snapshot_result=context._snapshot_dict,
            )
        except (ValueError, PermissionError, ApiError, ReviewPageError) as exc:
            # All raised before any save: the review guard runs before the edit request.
            return refusal(exc)
        except WikiApiError as exc:
            # The edit is saved before the final reads, so a wiki error here may follow a
            # successful save; never present it as a refusal that is safe to retry.
            return {
                **refusal(exc),
                "error_code": "outcome_unknown",
                "message": "저장 결과를 확인하지 못했습니다. 저장됐을 수 있으니 get_wiki_page로 "
                "다시 읽은 뒤에만 다시 시도하세요.",
                "transient": False,  # not safe to retry blindly
            }
