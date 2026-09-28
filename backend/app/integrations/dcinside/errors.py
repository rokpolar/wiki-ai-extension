"""디시인사이드 연동 오류 타입.

모든 오류는 `code`(사용자 메시지·로그 분류용)와 `retryable`(다시 시도할 가치가 있는지)을 가진다.
"""


class DcError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class InvalidDcUrlError(DcError, ValueError):
    """디시 글 URL 형식이 잘못되었다."""

    def __init__(self, code: str, message: str):
        super().__init__(code, message, retryable=False)


class DcFetchError(DcError):
    """HTTP 요청 실패·차단·빈 응답 (code: FETCH_FAILED, FETCH_TIMEOUT, BLOCKED, EMPTY, ...)."""


class DcParseError(DcError):
    """HTML 구조가 예상과 달라 파싱하지 못했다 (디시 페이지 구조 변경 신호일 수 있음)."""
