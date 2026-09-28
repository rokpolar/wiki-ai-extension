class InvalidDcUrlError(ValueError):
    """디시인사이드 URL 형식이 잘못되었을 때 발생하는 예외."""

    def __init__(self, code: str, message: str):
        """오류 코드와 메시지로 예외를 초기화합니다."""
        self.code = code
        super().__init__(message)


class DcFetchError(RuntimeError):
    """디시인사이드 페이지 HTTP 요청 실패 시 발생하는 예외."""

    def __init__(self, code: str, message: str):
        """오류 코드와 메시지로 예외를 초기화합니다."""
        self.code = code
        super().__init__(message)


class DcParseError(RuntimeError):
    """디시인사이드 HTML 파싱 실패 시 발생하는 예외."""

    def __init__(self, code: str, message: str):
        """오류 코드와 메시지로 예외를 초기화합니다."""
        self.code = code
        super().__init__(message)
