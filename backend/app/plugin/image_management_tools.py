"""Operations use authenticated scope; read paths never initialize storage."""

from app.plugin import tools as adapter
from app.plugin.image_job_runtime import retry_job
from app.plugin.image_management import job_detail, list_jobs, pipeline_metrics


def register_tools(mcp):
    @mcp.tool(title="List image pipeline jobs", annotations=adapter.READ_EXTERNAL)
    async def list_image_jobs(
        filters: dict | None = None, limit: int = 20, offset: int = 0
    ) -> dict:
        """Read current account/wiki jobs. Filter manufacturer, product_name, status, quality_status, match_status, rights_status, failure_reason, verified_after/before or retryable."""
        session = await adapter.run_sync(adapter._session)
        principal = await adapter.run_sync(adapter._draft_principal, session)
        return await adapter.run_sync(
            list_jobs, principal, filters=filters, limit=limit, offset=offset
        )

    @mcp.tool(title="Get image pipeline job", annotations=adapter.READ_EXTERNAL)
    async def get_image_job(job_id: str) -> dict:
        """Read scoped product identity, image candidates, file checks, match/rights evidence, review audit, missing search stages and execution history."""
        session = await adapter.run_sync(adapter._session)
        principal = await adapter.run_sync(adapter._draft_principal, session)
        return await adapter.run_sync(job_detail, principal, job_id)

    @mcp.tool(title="Read image pipeline metrics", annotations=adapter.READ_EXTERNAL)
    async def image_pipeline_metrics() -> dict:
        """Read account/wiki counts, discovery, validation, upload and reflection rates. Unmeasured legacy requests remain unknown."""
        session = await adapter.run_sync(adapter._session)
        principal = await adapter.run_sync(adapter._draft_principal, session)
        return await adapter.run_sync(pipeline_metrics, principal)

    @mcp.tool(title="Retry a failed image search", annotations=adapter.WRITE_EXTERNAL_IMAGE)
    async def retry_image_job(job_id: str) -> dict:
        """Retry only failed, due transient acquisition. Never uploads; rights/model holds require new evidence and upload uncertainty uses manifest recovery."""
        session = await adapter.run_sync(adapter._write_session)
        principal = await adapter.run_sync(adapter._draft_principal, session)
        return await adapter.run_sync(retry_job, principal, job_id)
