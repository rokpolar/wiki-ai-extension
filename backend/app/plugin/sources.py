"""문서 작성 자료로 쓸 외부 글을 읽어 텍스트로 돌려준다 (디시 글, 일반 웹 페이지)."""

from __future__ import annotations

from bs4 import BeautifulSoup

from app.integrations.dcinside import DcClient, parse_dc_post, parse_dc_url
from app.integrations.http import FetchError, fetch

MIN_CHARS = 1000
MAX_CHARS = 60000
_NON_TEXT_TAGS = ["script", "style", "noscript", "svg"]


def _clip(text: str, max_chars: int) -> tuple[str, bool]:
    """max_chars를 [MIN_CHARS, MAX_CHARS]로 맞춰 자르고 (본문, 잘렸는지)를 반환한다."""
    cap = max(MIN_CHARS, min(max_chars, MAX_CHARS))
    return text[:cap], len(text) > cap


def extract_dcinside_post(url: str, max_chars: int = 30000) -> dict:
    """디시인사이드 글 URL에서 제목과 본문을 추출한다."""
    parts = parse_dc_url(url.strip())
    html = DcClient().get_html(parts.canonical_url)
    post = parse_dc_post(html, parts)
    body, truncated = _clip(post.body_text, max_chars)
    return {
        "source_url": post.source_url,
        "title": post.title,
        "body_text": body,
        "truncated": truncated,
        "gallery_name": post.gallery_name,
        "posted_at": post.posted_at,
        "image_count": len(post.images),
    }


def fetch_page_text(url: str, max_chars: int = 30000) -> dict:
    """공개 웹 페이지를 받아(SSRF 방어) 스크립트·스타일을 뺀 읽을 수 있는 텍스트를 반환한다."""
    result = fetch(url.strip())
    if result.status < 200 or result.status >= 300:
        raise FetchError("FETCH_HTTP_ERROR", f"원문 요청 실패: HTTP {result.status}")
    soup = BeautifulSoup(result.text, "html.parser")
    for node in soup(_NON_TEXT_TAGS):
        node.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
    body, truncated = _clip(text, max_chars)
    return {
        "requested_url": url,
        "final_url": result.url,
        "title": title,
        "text": body,
        "truncated": truncated,
    }
