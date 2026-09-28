"""범용 URL 페이지 fetch 및 텍스트 추출 모듈.

로그인 필요, 봇 차단, CAPTCHA 감지 시 즉시 실패하며 재시도하지 않는다.
"""

import re
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from app.core.config import settings

_USER_AGENT = "Mozilla/5.0 (compatible; WikiAIExtensionBot/1.0; +https://sffwiki.org/ai-extension)"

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

_REMOVE_TAGS = {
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
}

_MAX_EXTRACTED_CHARS = 10_000


class UrlFetchError(Exception):
    """URL 가져오기 과정에서 복구 불가능한 오류."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _detect_final_url_issues(final_url: str) -> None:
    """최종 리다이렉트 URL에 로그인 경로가 포함되면 예외를 던진다."""
    path = urlparse(final_url).path
    if _LOGIN_URL_PATTERNS.search(path):
        raise UrlFetchError(
            "LOGIN_REQUIRED",
            f"페이지 접근 시 로그인 페이지로 리다이렉트되었습니다: {final_url}",
        )


def _detect_page_content_issues(text: str) -> None:
    """HTML 소스에서 CAPTCHA, 봇 차단, 로그인 요구 징후를 감지하면 예외를 던진다."""
    sample = text[:8000]

    if _CAPTCHA_PATTERNS.search(sample):
        raise UrlFetchError(
            "CAPTCHA_DETECTED",
            "페이지에서 CAPTCHA가 감지되었습니다. 자동 추출이 불가능합니다.",
        )

    if _BOT_BLOCK_PATTERNS.search(sample):
        raise UrlFetchError(
            "BLOCKED",
            "봇 차단 페이지가 반환되었습니다 (Cloudflare 또는 유사 보호).",
        )

    if _LOGIN_TEXT_PATTERNS.search(sample):
        raise UrlFetchError(
            "LOGIN_REQUIRED",
            "페이지가 로그인을 요구하고 있습니다.",
        )


def _extract_text_from_html(html: str, url: str) -> tuple[str, str]:
    """HTML에서 제목과 본문 텍스트를 추출한다.

    Returns:
        (title, body_text) 튜플.
    """
    soup = BeautifulSoup(html, "html.parser")

    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    if not title:
        og_title = soup.find("meta", property="og:title")
        if og_title:
            title = og_title.get("content", "").strip()

    for tag in soup.find_all(_REMOVE_TAGS):
        tag.decompose()

    body_elem = (
        soup.find("article")
        or soup.find("main")
        or soup.find(id=re.compile(r"(content|main|article|post|body)", re.I))
        or soup.find(class_=re.compile(r"(content|main|article|post|body)", re.I))
        or soup.body
    )

    raw_text = (body_elem or soup).get_text(separator="\n")

    lines = [line.strip() for line in raw_text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)

    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    if len(cleaned) > _MAX_EXTRACTED_CHARS:
        cleaned = cleaned[:_MAX_EXTRACTED_CHARS] + "\n\n[... 내용 초과로 잘림]"

    return title, cleaned


def fetch_url_content(url: str) -> dict:
    """URL에서 텍스트 콘텐츠를 추출한다.

    Returns:
        {
            "url": str,           # 최종 URL (리다이렉트 후)
            "title": str,         # 페이지 제목
            "text": str,          # 추출된 본문 텍스트
            "content_length": int
        }

    Raises:
        UrlFetchError: 로그인 필요, 봇 차단, CAPTCHA, 네트워크 오류 등.
    """
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": _USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
            },
            timeout=settings.DC_FETCH_TIMEOUT,
            allow_redirects=True,
        )
    except requests.Timeout as exc:
        raise UrlFetchError(
            "FETCH_TIMEOUT",
            f"페이지 요청 시간이 초과되었습니다 (timeout={settings.DC_FETCH_TIMEOUT}s): {exc}",
        ) from exc
    except requests.RequestException as exc:
        raise UrlFetchError("FETCH_FAILED", f"페이지 요청에 실패했습니다: {exc}") from exc

    final_url = resp.url

    if resp.status_code in {401}:
        raise UrlFetchError("LOGIN_REQUIRED", "페이지가 인증을 요구합니다 (HTTP 401).")

    if resp.status_code in {403}:
        raise UrlFetchError(
            "BLOCKED",
            f"접근이 거부되었습니다 (HTTP 403): {final_url}",
        )

    if resp.status_code in {429}:
        raise UrlFetchError(
            "BLOCKED",
            "요청이 너무 많아 차단되었습니다 (HTTP 429 Too Many Requests).",
        )

    if resp.status_code >= 400:
        raise UrlFetchError(
            "FETCH_FAILED",
            f"페이지를 가져올 수 없습니다 (HTTP {resp.status_code}): {final_url}",
        )

    _detect_final_url_issues(final_url)
    _detect_page_content_issues(resp.text)

    title, text = _extract_text_from_html(resp.text, final_url)

    if not text.strip():
        raise UrlFetchError(
            "PARSE_FAILED",
            "페이지에서 텍스트를 추출하지 못했습니다. JavaScript 렌더링이 필요한 페이지일 수 있습니다.",
        )

    return {
        "url": final_url,
        "title": title,
        "text": text,
        "content_length": len(text),
    }
