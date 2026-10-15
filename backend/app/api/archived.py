"""Retired web-AI APIs never dispatch jobs or touch their preserved data."""

from fastapi import APIRouter

from app.core.errors import ApiError

router = APIRouter()


def retired(path: str = ""):
    raise ApiError(
        410, "FEATURE_ARCHIVED", "웹 AI 기능은 보관되었습니다. MCP 초안 관리를 사용하세요."
    )


for prefix in (
    "/api/generate",
    "/api/append",
    "/api/dcimport",
    "/api/drafts",
    "/api/tasks",
    "/api/templates",
    "/api/pages",
    "/api/limits",
    "/api/admin/queue",
    "/api/admin/dashboard/stats",
    "/api/admin/dashboard/jobs",
):
    for route in (prefix, prefix + "/{path:path}"):
        router.add_api_route(route, retired, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
