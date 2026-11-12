"""MediaWiki integration error types."""


class MediaWikiError(RuntimeError):
    """General MediaWiki integration error."""


class MediaWikiNotConfigured(MediaWikiError):
    """MW_SITE_URL is not configured."""

    def __init__(self) -> None:
        super().__init__("위키 URL(MW_SITE_URL)이 설정되지 않았습니다.")


class WikiApiError(MediaWikiError):
    """Action API failure. transient=True indicates a retryable network or server error."""

    def __init__(self, message: str, *, code: str = "", transient: bool = False):
        super().__init__(message)
        self.code = code
        self.transient = transient


class WikiUnavailableError(WikiApiError):
    """Wiki connection failed or the response was malformed; retry may succeed."""

    def __init__(self, message: str):
        super().__init__(message, code="unavailable", transient=True)


class PageConflictError(MediaWikiError):
    """The page title exists already or the target page is missing."""


class WikiPermissionError(MediaWikiError, PermissionError):
    """Write denied due to an expired session, missing rights, page protection or similar
    restrictions.
    """
