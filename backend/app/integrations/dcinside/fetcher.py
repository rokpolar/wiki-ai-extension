import requests

from app.core.config import settings
from app.integrations.dcinside.errors import DcFetchError

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; WikiAIExtensionBot/1.0; +https://sffwiki.org/ai-extension)"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Referer": "https://gall.dcinside.com/",
}


def fetch_post_html(url: str) -> str:
    """디시인사이드 글 URL에서 HTML 본문을 HTTP로 가져옵니다."""
    try:
        response = requests.get(
            url,
            headers=DEFAULT_HEADERS,
            timeout=settings.DC_FETCH_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise DcFetchError("FETCH_FAILED", f"디시 페이지 요청 실패: {exc}") from exc

    if response.status_code in {403, 429}:
        raise DcFetchError(
            "BLOCKED", f"디시 페이지 접근이 차단되었습니다 (HTTP {response.status_code})."
        )

    if response.status_code != 200:
        raise DcFetchError(
            "FETCH_FAILED",
            f"디시 페이지를 가져올 수 없습니다 (HTTP {response.status_code}).",
        )

    html = response.text
    if "write_div" not in html:
        raise DcFetchError("FETCH_INVALID", "디시 글 본문을 찾을 수 없는 응답입니다.")

    return html
