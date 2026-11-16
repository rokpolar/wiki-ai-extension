"""Direct tool registration."""

from __future__ import annotations

from app.core.async_io import run_sync
from app.documents import direct as direct_creation
from app.integrations.mediawiki.deletions import delete_page
from app.integrations.mediawiki.moves import move_page
from app.mcp_server import context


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
