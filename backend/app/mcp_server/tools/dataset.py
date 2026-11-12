"""automation tools."""

from __future__ import annotations

import app.images.backfill_view as photo_backfill_view
from app.core.errors import AppError
from app.mcp_server import context


def register_tools(mcp):
    @mcp.tool(title="Read collected product data", annotations=context.READ_ONLY)
    def get_collection_dataset(product_ids: list[str], latest_only: bool = True) -> dict:
        """Read retained research, source-linked facts, prose, images and real outcomes.

        Owner scoped. At most 20 explicit product IDs. Research remains available when
        publication failed; captured research is not a claim of factual verification.
        """
        from app.dataset import dataset

        session = context._session()
        if not 1 <= len(product_ids) <= 20:
            raise AppError("one_to_twenty_product_ids_required")
        return dataset.export_rows(
            session.username, product_ids=product_ids, latest_only=latest_only
        )

    @mcp.tool(title="Read representative-photo backfill queue", annotations=context.READ_ONLY)
    def get_photo_backfill(
        limit: int = 20, offset: int = 0, include_image_jobs: bool = False
    ) -> dict:
        """Read missing-photo tasks for this connected account and wiki.

        By default preserve the legacy projection response. Set
        include_image_jobs=True to include current image_jobs tasks, such as SFX
        articles, and explicitly mark unbound legacy rows for migration review.
        A pending image job is never proof of reusable image rights.
        """
        from app.dataset import dataset

        session = context._session()
        if not 1 <= limit <= 100 or offset < 0:
            raise AppError("invalid_backfill_pagination")
        if include_image_jobs:
            principal = context._draft_principal(session)
            return photo_backfill_view.list_missing_photo_tasks(
                session.username,
                principal.account_id,
                principal.wiki_id,
                limit=limit,
                offset=offset,
            )
        return {"items": dataset.photo_backfill(session.username, limit=limit, offset=offset)}
