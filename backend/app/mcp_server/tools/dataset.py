"""automation tools."""

from __future__ import annotations

from app.core.errors import AppError
from app.dataset import dataset
from app.mcp_server import context


def register_tools(mcp):
    @mcp.tool(title="Read collected product data", annotations=context.READ_ONLY)
    def get_collection_dataset(product_ids: list[str], latest_only: bool = True) -> dict:
        """Read retained research, source-linked facts, prose, images and real outcomes.

        Owner scoped. At most 20 explicit product IDs. Research remains available when
        publication failed; captured research is not a claim of factual verification.
        """

        session = context._session()
        if not 1 <= len(product_ids) <= 20:
            raise AppError("one_to_twenty_product_ids_required")
        return dataset.export_rows(
            session.username, product_ids=product_ids, latest_only=latest_only
        )
