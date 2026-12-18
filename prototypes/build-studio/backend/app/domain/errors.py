"""Framework-free error types shared by the domain and service layers."""

from __future__ import annotations

from typing import Any


class ServiceError(Exception):
    """A service-layer failure that the API layer renders as ``{"detail": ...}``.

    Mirrors ``fastapi.HTTPException``'s ``status_code``/``detail``/``headers`` so the
    HTTP translation in ``app.api.main`` is byte-for-byte identical.
    """

    def __init__(self, status_code: int, detail: Any = None, headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code, detail)
        self.status_code = status_code
        self.detail = detail
        self.headers = headers
