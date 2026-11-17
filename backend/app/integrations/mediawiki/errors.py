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


class ReviewPageError(WikiApiError):
    """People alone write review subpages and the product page's {{후기 목록}}."""

    MESSAGES = {
        "review_page_human_only": "후기 문서는 사람만 쓰고 고칩니다. AI는 후기 문서를 만들거나 "
        "수정·이동·삭제할 수 없습니다.",
        "review_list_removed": "제품 문서의 {{후기 목록}}을 지울 수 없습니다. 그대로 두고 다시 "
        "제출하세요.",
    }

    def __init__(self, code: str = "review_page_human_only"):
        super().__init__(self.MESSAGES[code], code=code)


class PageConflictError(MediaWikiError):
    """The page title exists already or the target page is missing."""


class WikiPermissionError(MediaWikiError, PermissionError):
    """Write denied due to an expired session, missing rights, page protection or similar
    restrictions.
    """
