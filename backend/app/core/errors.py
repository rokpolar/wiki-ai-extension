"""API 오류 — 모든 오류 응답은 {"error": 메시지, "code": 코드} 모양이다."""

from __future__ import annotations


class ApiError(Exception):
    """라우터·의존성·서비스 어디서든 던지면 전역 핸들러가 JSON 오류 응답으로 바꾼다."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
