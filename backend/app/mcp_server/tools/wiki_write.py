"""V2 write tools: save_wiki_page (the one article write path), submit_review,
move_wiki_page and delete_wiki_page.
"""

from __future__ import annotations

from app.core.async_io import run_sync
from app.documents import reviews
from app.integrations.mediawiki.deletions import delete_page
from app.integrations.mediawiki.moves import move_page
from app.mcp_server import context
from app.mcp_server.tools.direct import REFUSED, refusal
from app.wiki.pages import save_page


def register_tools(mcp):
    @mcp.tool(title="Save SFFWiki page", annotations=context.WRITE_PUBLISH)
    async def save_wiki_page(
        page_title: str,
        wikitext: str = "",
        summary: str = "",
        base_revision_id: int | None = None,
        section_title: str = "",
        append_section: str = "",
        photo_filename: str = "",
        allow_section_delete: bool = False,
        dry_run: bool = False,
    ) -> dict:
        """Create or edit one main-namespace article and publish it. The only article write.

        New page: wikitext = infobox + full body, base_revision_id omitted. A page naming
        the same product already existing is refused (duplicate_page); similar_pages warns.
        Existing page: read get_wiki_page first and pass its revision_id as
        base_revision_id. Prefer section edits: section_title replaces that section's body
        with wikitext; append_section adds a new section (wikitext = its body) before
        각주/같이 보기/외부 링크. photo_filename (from upload_wiki_image) fills an empty
        infobox photo field or adds a thumbnail when the template has none; alone, without
        wikitext, it inserts only the photo. Existing photos are never replaced.
        The server auto-normalizes product infoboxes and maintains 정규화 사양/SKU 사양
        (unparsed values warn with infobox_format_hint without blocking). Removing existing
        sections, <ref>, categories or files is refused unless the user asked for it and
        allow_section_delete=true. dry_run=true checks and returns the result without saving.
        Success is saved=true with revision_id and url; already_applied=true means an
        earlier identical attempt had already saved. Refusals return error_code and message.
        """
        try:
            session = await run_sync(context._write_session)
        except REFUSED as exc:
            return {"saved": False, "published": False, **refusal(exc)}
        return await run_sync(
            lambda: save_page(
                session=session,
                page_title=page_title,
                wikitext=wikitext,
                summary=summary,
                base_revision_id=base_revision_id,
                section_title=section_title,
                append_section=append_section,
                photo_filename=photo_filename,
                allow_section_delete=allow_section_delete,
                dry_run=dry_run,
            )
        )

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
        """Post a review the user gave you (their text and optional attached photos) as
        제품/후기/<connected username>. Never write a review the user did not supply.

        Call once with dry_run=false when the user asks to post. Keep review_text exactly as
        written. For a community post URL, summarize its facts briefly in your own words and
        pass the URL as source_url; never copy its images. setup is the optional 사용 구성
        line. The product page must exist; a saved review is never edited by the AI.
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

    @mcp.tool(title="Move SFFWiki page", annotations=context.WRITE_REPLACE)
    async def move_wiki_page(
        page_title: str,
        new_title: str,
        expected_page_id: int,
        base_revision_id: int,
        reason: str,
        dry_run: bool = True,
    ) -> dict:
        """Rename one main-namespace article, only on an explicit user move request.

        Read get_wiki_page first and pass its page_id and revision_id. Default dry_run=true
        checks without moving; dry_run=false moves and leaves a redirect at the old title.
        Existing destinations and redirect sources are refused. Only moved=true and
        verified=true confirm the move; move_outcome_unknown means read both titles before
        any retry.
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
        except REFUSED as exc:
            return refusal(exc)

    @mcp.tool(title="Delete SFFWiki page", annotations=context.WRITE_REPLACE)
    async def delete_wiki_page(
        page_title: str,
        expected_page_id: int,
        base_revision_id: int,
        reason: str,
        dry_run: bool = True,
        delete_file_ids: list[int] | None = None,
    ) -> dict:
        """Delete one main-namespace page the user explicitly asked to delete.

        Read get_wiki_page first and pass its page_id and revision_id. Default dry_run=true
        checks without deleting. A review page (제품/후기/...) can be deleted only by the
        account that created it; its dry run lists its photos with deletable, and only the
        file_page_id values the user agreed to go in delete_file_ids. Only deleted=true and
        verified=true confirm deletion; delete_outcome_unknown means inspect the page before
        any retry.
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
        except REFUSED as exc:
            return refusal(exc)
