"""Drafts tool registration."""

from __future__ import annotations

from app.drafts import listing as draft_listing
from app.drafts import management as draft_management
from app.mcp_server import context


def register_tools(mcp):
    @mcp.tool(title="List private wiki drafts", annotations=context.READ_ONLY)
    def list_wiki_drafts(
        status: str = "",
        category: str = "",
        title: str = "",
        mode: str = "",
        created_after: str = "",
        created_before: str = "",
        updated_after: str = "",
        updated_before: str = "",
        completed: bool | None = None,
        sort: str = "updated_desc",
        limit: int = 20,
        cursor: str = "",
    ) -> dict:
        """List this verified OAuth account's private drafts without full text.

        Default: all statuses, updated_desc, 20 rows; maximum 100. Dates are ISO 8601 (UTC
        when no offset). Sorts: updated_desc/asc, created_desc/asc, title_desc/asc. Continue
        next_cursor with unchanged filters. completed means actual confirmed publication;
        review_completed only means private draft review. Unknown wiki state yields stale=null.
        """
        session = context._session()
        return draft_listing.list_drafts(
            context._draft_principal(session),
            session.wiki_cookies,
            status=status,
            category=category,
            title=title,
            mode=mode,
            created_after=created_after,
            created_before=created_before,
            updated_after=updated_after,
            updated_before=updated_before,
            completed=completed,
            sort=sort,
            limit=limit,
            cursor=cursor,
        )

    @mcp.tool(title="Read a private wiki draft", annotations=context.READ_ONLY)
    def get_wiki_draft(draft_id: str) -> dict:
        """Read full private wikitext, Record/hash, reviews, approval and publish readiness.

        Use this to review or reuse a saved draft. draft_reported means private review completed,
        not publication. No approval is created and nothing is saved or published.
        """
        session = context._session()
        return draft_management.detail(
            context._draft_principal(session), draft_id.strip(), session.wiki_cookies
        )
