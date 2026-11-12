"""Shared DCInside HTTP client for posts, lists, Gallog pages and images."""

from __future__ import annotations

from collections.abc import Callable

from app.core.config import settings
from app.integrations.dcinside.errors import DcFetchError
from app.integrations.http import FetchError, FetchResult, build_public_session, fetch

DC_HEADERS = {
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Referer": "https://gall.dcinside.com/",
}
GALLERY_BASE_URL = "https://gall.dcinside.com"
GALLOG_BASE_URL = "https://gallog.dcinside.com"


class DcClient:
    """Call throttle before requests when supplied; convert blocking, failures and empty
    responses to DcFetchError.
    """

    def __init__(self, *, session=None, throttle: Callable[[], None] | None = None):
        self.session = session or build_public_session(DC_HEADERS)
        self.throttle = throttle

    def _get(
        self, url: str, *, params: dict | None = None, max_bytes: int | None = None
    ) -> FetchResult:
        if self.throttle:
            self.throttle()
        try:
            response = fetch(url, session=self.session, params=params, max_bytes=max_bytes)
        except FetchError as exc:
            raise DcFetchError(exc.code, f"디시 요청 실패: {exc}") from exc
        if response.status in (403, 429):
            raise DcFetchError("BLOCKED", f"디시 요청이 차단되었습니다 (HTTP {response.status}).")
        if response.status != 200:
            raise DcFetchError("FETCH_FAILED", f"디시 요청 실패 (HTTP {response.status}).")
        return response

    def get_html(self, url: str, *, params: dict | None = None) -> str:
        html = self._get(url, params=params).text
        if not html.strip():
            raise DcFetchError("EMPTY", "디시가 HTTP 200 빈 응답을 반환했습니다.")
        return html

    def get_image(self, url: str) -> FetchResult:
        return self._get(url, max_bytes=settings.DC_MAX_IMAGE_BYTES)
