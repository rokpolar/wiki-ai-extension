"""API errors use the response shape {"error": message, "code": code}."""

from __future__ import annotations


class ApiError(Exception):
    """Raise from routers, dependencies or services; the global handler returns a JSON error."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class AppError(ValueError):
    """Domain error; ValueError compatibility remains until callers are migrated."""

    def __init__(self, code, message_ko=None, status=400, retryable=False, details=None):
        super().__init__(code if message_ko is None else message_ko)
        self.code = code
        self.message_ko = message_ko
        self.status = status
        self.retryable = retryable
        self.details = details


def error_result(error, *, outcome="blocked", published=False, **extra):
    return {
        **({"outcome": outcome} if outcome is not None else {}),
        **({"published": published} if published is not None else {}),
        "error_code": error.code
        if isinstance(error, AppError)
        else str(error)
        if isinstance(error, Exception)
        else error,
        **extra,
    }


def issue(code, message, **extra):
    return {"code": code, "message": message, **extra}
