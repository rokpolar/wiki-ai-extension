"""HTTP API 라우터 모음.

ROUTERS의 순서가 곧 FastAPI 경로 매칭 순서다. 리터럴 경로가 경로 파라미터보다
앞서야 하는 라우터(api.admin_bot)가 있으니 순서를 바꿀 때는 주의한다.
"""

from app.api import (
    admin_bot,
    admin_dashboard,
    admin_queue,
    auth_routes,
    documents,
    drafts_routes,
    system,
)

ROUTERS = (
    system.router,
    auth_routes.router,
    documents.router,
    drafts_routes.router,
    admin_queue.router,
    admin_dashboard.router,
    admin_bot.router,
)

__all__ = ["ROUTERS"]
