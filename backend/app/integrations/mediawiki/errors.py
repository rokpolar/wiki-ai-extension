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
        "review_page_human_only": "후기 문서는 사용자가 직접 쓰거나 submit_review로 올립니다. "
        "AI는 후기 문서를 고치거나 옮길 수 없습니다.",
        "review_page_not_own": "후기 문서는 연결한 계정이 처음 만든 것만 지울 수 있습니다. "
        "다른 사람의 후기는 위키 관리자에게 삭제를 요청하세요.",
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
