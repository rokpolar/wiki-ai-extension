"""Global exception handlers normalize errors to {"error": message, "code": code}."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import ApiError
from app.integrations.mediawiki import MediaWikiNotConfigured, WikiUnavailableError

logger = logging.getLogger(__name__)

_HTTP_CODES = {
    400: "BAD_REQUEST",
    401: "LOGIN_REQUIRED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    413: "PAYLOAD_TOO_LARGE",
}


def error_json(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message, "code": code})


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return error_json(exc.status_code, exc.code, exc.message)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "HTTP_ERROR")
        return error_json(exc.status_code, code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(part) for part in first.get("loc", ())[1:]) or "request"
        return error_json(
            422, "VALIDATION_ERROR", f"입력값이 올바르지 않습니다 ({field}): {first.get('msg', '')}"
        )

    @app.exception_handler(MediaWikiNotConfigured)
    async def _wiki_not_configured(_request: Request, exc: MediaWikiNotConfigured) -> JSONResponse:
        return error_json(503, "WIKI_NOT_CONFIGURED", str(exc))

    @app.exception_handler(WikiUnavailableError)
    async def _wiki_unavailable(_request: Request, exc: WikiUnavailableError) -> JSONResponse:
        logger.warning("위키 API 오류: %s", exc)
        return error_json(
            503, "WIKI_UNAVAILABLE", "위키 서버에 연결하지 못했습니다. 잠시 후 다시 시도하세요."
        )
