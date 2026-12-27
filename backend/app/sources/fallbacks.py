"""What to do instead when a source refuses automated reading.

The hint is data an agent can act on: it names the blocked URLs and the sanctioned ways to get
the same evidence. Getting past a login, CAPTCHA or bot-protection challenge is never one of them.
"""

from __future__ import annotations

from urllib.parse import urlsplit

MAX_BLOCKED_URLS = 10

_OPTIONS = (
    {
        "type": "official_manual_pdf",
        "action": (
            "제조사 공식 지원/다운로드 페이지의 매뉴얼·데이터시트 PDF를 찾으세요. "
            "fetch_source_url은 PDF 본문을 읽지 않으므로 PDF는 직접 열어 확인하세요."
        ),
    },
    {
        "type": "alternate_source",
        "action": (
            "제조사 프레스/미디어 갤러리, 다른 지역 공식 사이트, 공식 CDN, Wikimedia Commons, "
            "판매처·리뷰 페이지처럼 공개된 다른 URL로 다시 시도하세요."
        ),
        "tools": ["find_page_images", "fetch_source_url"],
    },
    {
        "type": "user_attachment",
        "action": "사용자에게 사진, 스크린샷 또는 매뉴얼 파일을 대화에 직접 첨부해 달라고 요청하세요.",
        "tools": ["upload_wiki_image"],
        "parameter": "photo",
    },
)


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def blocked_source_fallback(urls: list[str], *, challenge: bool = False) -> dict:
    """The structured fallback for sources that answered 403 or a bot-protection challenge."""
    blocked = list(dict.fromkeys(url for url in urls if url))
    hosts = list(dict.fromkeys(host for host in map(_host, blocked) if host))
    cause = "봇 차단/CAPTCHA 확인 화면" if challenge else "접근 거부"
    return {
        "reason": "bot_challenge" if challenge else "access_denied",
        "blocked_hosts": hosts[:MAX_BLOCKED_URLS],
        "blocked_urls": blocked[:MAX_BLOCKED_URLS],
        "retry_same_url": False,
        "message": (
            f"{', '.join(hosts[:3]) or '원본 사이트'}에서 자동 요청을 막았습니다({cause}). "
            "같은 URL을 반복하거나 차단을 우회하지 말고 공식 매뉴얼 PDF, 다른 공식 이미지 출처, "
            "사용자 직접 첨부 순서로 진행하세요."
        ),
        "options": [dict(option) for option in _OPTIONS],
    }
