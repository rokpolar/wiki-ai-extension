"""문서 작성 자료로 쓸 외부 글을 읽어 텍스트로 돌려준다 (디시 글, 일반 웹 페이지)."""

from __future__ import annotations

from bs4 import BeautifulSoup

from app.integrations.dcinside import DcClient, parse_dc_post, parse_dc_url
from app.integrations.http import FetchError, fetch
from app.sources.errors import fetch_failure, http_failure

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
    """공개 웹 페이지를 받아 읽을 수 있는 텍스트를 반환한다.

    원격 차단·타임아웃·DNS 실패는 예외 대신 success=false 결과로 돌려 호출자가 배치를 계속하게 한다.
    """
    target = url.strip()
    try:
        result = fetch(target)
    except FetchError as exc:
        return fetch_failure(target, exc)
    if result.status < 200 or result.status >= 300:
        failure = http_failure(result.url or target, result.status)
        if result.status in {401, 403, 406, 468}:
            failure["message"] = "Remote server blocked automated access."
        return failure
    soup = BeautifulSoup(result.text, "html.parser")
    for node in soup(_NON_TEXT_TAGS):
        node.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
    body, truncated = _clip(text, max_chars)
    return {
        "success": True,
        "requested_url": url,
        "final_url": result.url,
        "title": title,
        "text": body,
        "truncated": truncated,
    }
