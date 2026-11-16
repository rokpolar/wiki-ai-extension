"""Operations use authenticated scope; read paths never initialize storage."""

from typing import Literal

from app.core.async_io import run_sync
from app.images.management import job_detail, list_jobs
from app.mcp_server import context


def register_tools(mcp):
    @mcp.tool(title="List image pipeline jobs", annotations=context.READ_EXTERNAL)
    async def list_image_jobs(
        filters: dict | None = None,
        limit: int = 20,
        offset: int = 0,
        view: Literal["all", "backfill"] = "all",
    ) -> dict:
        """Read current account/wiki jobs. Filter manufacturer, product_name, status, quality_status, match_status, rights_status, failure_reason, verified_after/before or retryable. Includes metrics for all scoped jobs; filters affect items only. view=backfill combines missing-photo jobs with retained legacy tasks before filtering and pagination. Unbound legacy rows remain migration_review, never image-use permission."""
        session = await run_sync(context._session)
        principal = await run_sync(context._draft_principal, session)
        return await run_sync(
            list_jobs, principal, filters=filters, limit=limit, offset=offset, view=view
        )

    @mcp.tool(title="Get image pipeline job", annotations=context.READ_EXTERNAL)
    async def get_image_job(job_id: str) -> dict:
        """Read scoped product identity, image candidates, file checks, match/rights evidence, review audit, missing search stages and execution history."""
        session = await run_sync(context._session)
        principal = await run_sync(context._draft_principal, session)
        return await run_sync(job_detail, principal, job_id)
