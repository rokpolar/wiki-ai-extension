"""미디어위키 연동 오류 타입."""


class MediaWikiError(RuntimeError):
    """미디어위키 연동 과정의 일반 오류."""


class MediaWikiNotConfigured(MediaWikiError):
    """MW_SITE_URL이 설정되지 않았다."""

    def __init__(self) -> None:
        super().__init__("위키 URL(MW_SITE_URL)이 설정되지 않았습니다.")


class WikiApiError(MediaWikiError):
    """Action API 호출 실패.

    `transient`가 True면 네트워크·5xx처럼 다시 시도할 만한 오류다.
    """

    def __init__(self, message: str, *, code: str = "", transient: bool = False):
        super().__init__(message)
        self.code = code
        self.transient = transient


class WikiUnavailableError(WikiApiError):
    """위키 서버에 연결할 수 없거나 응답이 깨졌다 (다시 시도할 만한 오류)."""

    def __init__(self, message: str):
        super().__init__(message, code="unavailable", transient=True)


class PageConflictError(MediaWikiError):
    """페이지 제목 충돌(이미 있음) 또는 편집 대상 문서가 없음."""


class WikiPermissionError(MediaWikiError, PermissionError):
    """위키 세션 만료·편집 권한 없음·보호 문서 등으로 쓰기가 거부되었다."""
