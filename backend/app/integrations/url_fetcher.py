"""범용 웹 페이지 fetch + 본문 텍스트 추출 (봇의 다나와·공식 스펙 페이지 수집용).

로그인 요구, 봇 차단, CAPTCHA가 감지되면 즉시 실패하며 재시도하지 않는다.
요청은 app.integrations.http.fetch를 거치므로 사설 주소 차단·응답 크기 제한이 적용된다.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.integrations.http import FetchError, fetch

_LOGIN_URL_PATTERNS = re.compile(
    r"/(login|signin|sign-in|auth|account|member|login\.php|user/login)",
    re.IGNORECASE,
)
_LOGIN_TEXT_PATTERNS = re.compile(
    r"(로그인이\s*필요|로그인\s*해야|회원만\s*이용|로그인\s*후\s*이용|sign\s*in\s*to\s*continue|"
    r"please\s*log\s*in|login\s*required|authentication\s*required)",
    re.IGNORECASE,
)
_CAPTCHA_PATTERNS = re.compile(
    r"(captcha|recaptcha|hcaptcha|i\s*am\s*not\s*a\s*robot|자동\s*입력\s*방지|보안\s*문자)",
    re.IGNORECASE,
)
_BOT_BLOCK_PATTERNS = re.compile(
    r"(just\s*a\s*moment|checking\s*your\s*browser|ddos.protection|cloudflare\s*ray\s*id|"
    r"access\s*denied|automated\s*access|bot\s*detection|이용이\s*제한|접근이\s*차단)",
    re.IGNORECASE,
)
_REMOVE_TAGS = [
    "script",
    "style",
    "noscript",
    "nav",
    "header",
    "footer",
    "aside",
    "advertisement",
    "iframe",
    "form",
]
_CONTENT_HINT = re.compile(r"(content|main|article|post|body)", re.I)
_DETECTION_SAMPLE_CHARS = 8000
MAX_EXTRACTED_CHARS = 10_000
_REQUEST_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
}


class UrlFetchError(Exception):
    """URL 가져오기 과정의 복구 불가능한 오류."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _check_status(status: int, final_url: str) -> None:
    if status == 401:
        raise UrlFetchError("LOGIN_REQUIRED", "페이지가 인증을 요구합니다 (HTTP 401).")
    if status == 403:
        raise UrlFetchError("BLOCKED", f"접근이 거부되었습니다 (HTTP 403): {final_url}")
    if status == 429:
        raise UrlFetchError("BLOCKED", "요청이 너무 많아 차단되었습니다 (HTTP 429).")
    if status >= 400:
        raise UrlFetchError(
            "FETCH_FAILED", f"페이지를 가져올 수 없습니다 (HTTP {status}): {final_url}"
        )


def _check_page_issues(final_url: str, html: str) -> None:
    """로그인 리다이렉트·CAPTCHA·봇 차단·로그인 요구 문구를 감지하면 예외를 던진다."""
    if _LOGIN_URL_PATTERNS.search(urlparse(final_url).path):
        raise UrlFetchError(
            "LOGIN_REQUIRED", f"페이지 접근 시 로그인 페이지로 리다이렉트되었습니다: {final_url}"
        )
    sample = html[:_DETECTION_SAMPLE_CHARS]
    if _CAPTCHA_PATTERNS.search(sample):
        raise UrlFetchError(
            "CAPTCHA_DETECTED", "페이지에서 CAPTCHA가 감지되었습니다. 자동 추출이 불가능합니다."
        )
    if _BOT_BLOCK_PATTERNS.search(sample):
        raise UrlFetchError(
            "BLOCKED", "봇 차단 페이지가 반환되었습니다 (Cloudflare 또는 유사 보호)."
        )
    if _LOGIN_TEXT_PATTERNS.search(sample):
        raise UrlFetchError("LOGIN_REQUIRED", "페이지가 로그인을 요구하고 있습니다.")


def extract_text_from_html(html: str) -> tuple[str, str]:
    """HTML에서 (제목, 본문 텍스트)를 추출한다. 본문은 MAX_EXTRACTED_CHARS에서 자른다."""
    soup = BeautifulSoup(html, "html.parser")

    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    if not title and (og_title := soup.find("meta", property="og:title")):
        title = (og_title.get("content") or "").strip()

    for tag in soup.find_all(_REMOVE_TAGS):
        tag.decompose()

    body = (
        soup.find("article")
        or soup.find("main")
        or soup.find(id=_CONTENT_HINT)
        or soup.find(class_=_CONTENT_HINT)
        or soup.body
        or soup
    )
    lines = (line.strip() for line in body.get_text(separator="\n").splitlines())
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(line for line in lines if line))
    if len(text) > MAX_EXTRACTED_CHARS:
        text = text[:MAX_EXTRACTED_CHARS] + "\n\n[... 내용 초과로 잘림]"
    return title, text


def fetch_url_content(url: str) -> dict:
    """URL에서 텍스트 콘텐츠를 추출해 {url, title, text, content_length}로 반환한다.

    Raises:
        UrlFetchError: 로그인 필요, 봇 차단, CAPTCHA, 차단된 주소, 네트워크 오류 등.
    """
    try:
        response = fetch(url, headers=_REQUEST_HEADERS)
    except FetchError as exc:
        raise UrlFetchError(exc.code, str(exc)) from exc

    _check_status(response.status, response.url)
    html = response.text
    _check_page_issues(response.url, html)

    title, text = extract_text_from_html(html)
    if not text.strip():
        raise UrlFetchError(
            "PARSE_FAILED",
            "페이지에서 텍스트를 추출하지 못했습니다. JavaScript 렌더링이 필요한 페이지일 수 있습니다.",
        )
    return {"url": response.url, "title": title, "text": text, "content_length": len(text)}
