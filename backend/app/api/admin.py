"""Read-only registration logs. Retired job APIs live in api.archived."""

from fastapi import APIRouter, Depends

from app.schemas import AdminLogListResponse
from app.services.auth import require_admin
from app.storage.admin_logs import list_admin_logs
from app.storage.common import clamp_pagination

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/dashboard/logs", response_model=AdminLogListResponse)
def dashboard_logs(
    username: str | None = None,
    level: str | None = None,
    step: str | None = None,
    source: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
):
    limit, offset = clamp_pagination(limit, offset)
    items, total = list_admin_logs(
        username=username or None,
        level=level or None,
        step=step or None,
        source=source or None,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}
