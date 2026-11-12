"""Bound dynamic OAuth client registration (POST /register) by IP rate and total client count
because it is publicly accessible without authentication.
"""

from __future__ import annotations

import time

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core import keys
from app.core.async_io import run_sync
from app.core.config import settings
from app.core.errors import ApiError
from app.core.redis import get_redis
from app.services import rate_limit

REGISTER_PATH = "/register"


def check_client_registration(request: Request) -> None:
    """Raise ApiError if registration is blocked: 503 for total capacity, 429 for IP rate."""
    client = get_redis()
    client.zremrangebyscore(keys.PLUGIN_OAUTH_CLIENT_INDEX, "-inf", int(time.time()))
    if client.zcard(keys.PLUGIN_OAUTH_CLIENT_INDEX) >= settings.PLUGIN_MAX_OAUTH_CLIENTS:
        raise ApiError(
            503,
            "OAUTH_CLIENT_LIMIT",
            "등록된 OAuth 클라이언트가 너무 많습니다. 잠시 후 다시 시도하세요.",
        )
    rate_limit.consume(
        f"plugin:register:ip:{rate_limit.client_ip(request)}",
        limit=settings.PLUGIN_REGISTER_IP_RATE_LIMIT,
        window_sec=settings.PLUGIN_REGISTER_RATE_WINDOW_SEC,
        message="OAuth 클라이언트 등록 요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
    )


class RegistrationLimitMiddleware:
    """Enforce limits before the MCP /register handler; rejected requests never reach it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("path") == REGISTER_PATH
            and scope.get("method") == "POST"
        ):
            try:
                await run_sync(check_client_registration, Request(scope))
            except ApiError as exc:
                error = "temporarily_unavailable" if exc.status_code == 503 else "slow_down"
                response = JSONResponse(
                    {"error": error, "error_description": exc.message},
                    status_code=exc.status_code,
                    headers={
                        "Cache-Control": "no-store",
                        "Retry-After": str(settings.PLUGIN_REGISTER_RATE_WINDOW_SEC),
                    },
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
