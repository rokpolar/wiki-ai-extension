"""MediaWiki operations used by the ChatGPT MCP plugin.

This module intentionally contains no LLM calls. ChatGPT produces the proposed
wikitext; this layer reads wiki state, validates revisions, uploads files and
commits the final edit with the authenticated user's MediaWiki session.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

from app.core.config import settings
from app.integrations.http import FetchError, fetch
from app.integrations.mediawiki import WikiApi, WikiApiError, page_url

_ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


@dataclass(frozen=True)
class PageSnapshot:
    page_title: str
    exists: bool
    revision_id: int | None
    revision_timestamp: str | None
    wikitext: str
    url: str


def get_page_snapshot(page_title: str, *, wiki_cookies: dict | None = None) -> PageSnapshot:
    api = WikiApi(cookies=wiki_cookies, timeout=15)
    payload = api.get(
        action="query",
        prop="revisions",
        titles=page_title,
        rvprop="ids|timestamp|content",
        rvslots="main",
    )
    pages = payload.get("query", {}).get("pages", [])
    page = pages[0] if pages else {}
    if page.get("missing") is True or page.get("pageid") is None:
        return PageSnapshot(page_title, False, None, None, "", page_url(page_title))

    revision = (page.get("revisions") or [{}])[0]
    slot = (revision.get("slots") or {}).get("main") or {}
    content = slot.get("content") or revision.get("content") or ""
    title = page.get("title") or page_title
    return PageSnapshot(
        page_title=title,
        exists=True,
        revision_id=int(revision["revid"]) if revision.get("revid") is not None else None,
        revision_timestamp=revision.get("timestamp"),
        wikitext=content,
        url=page_url(title),
    )


def create_page(
    page_title: str,
    wikitext: str,
    *,
    summary: str,
    wiki_cookies: dict,
) -> PageSnapshot:
    if not wikitext.strip():
        raise ValueError("빈 문서는 저장할 수 없습니다.")
    api = WikiApi(cookies=wiki_cookies, timeout=20)
    result = api.post(
        action="edit",
        title=page_title,
        text=wikitext,
        summary=summary,
        createonly=1,
        token=api.token("csrf"),
    ).get("edit", {})
    if result.get("result") != "Success":
        raise WikiApiError(f"위키 문서 생성 실패: {result}")
    return get_page_snapshot(result.get("title") or page_title, wiki_cookies=wiki_cookies)


def update_page(
    page_title: str,
    new_wikitext: str,
    *,
    base_revision_id: int,
    summary: str,
    wiki_cookies: dict,
) -> PageSnapshot:
    if not new_wikitext.strip():
        raise ValueError("빈 문서로 덮어쓸 수 없습니다.")
    current = get_page_snapshot(page_title, wiki_cookies=wiki_cookies)
    if not current.exists:
        raise ValueError(f"문서 '{page_title}'가 존재하지 않습니다.")
    if current.revision_id != base_revision_id:
        raise ValueError(
            "편집 충돌: 문서를 읽은 뒤 다른 편집이 저장되었습니다. "
            f"현재 revision={current.revision_id}, 요청 revision={base_revision_id}. "
            "문서를 다시 읽고 수정안을 재적용하세요."
        )

    api = WikiApi(cookies=wiki_cookies, timeout=20)
    result = api.post(
        action="edit",
        title=page_title,
        text=new_wikitext,
        summary=summary,
        baserevid=base_revision_id,
        nocreate=1,
        token=api.token("csrf"),
    ).get("edit", {})
    if result.get("result") != "Success":
        raise WikiApiError(f"위키 문서 수정 실패: {result}")
    return get_page_snapshot(result.get("title") or page_title, wiki_cookies=wiki_cookies)


def download_chatgpt_image(file_info: dict) -> dict:
    """Download a ChatGPT temporary file URL and convert it to the extension image shape."""
    url = str(file_info.get("download_url") or "").strip()
    if not url:
        raise ValueError("이미지 download_url이 없습니다.")
    result = fetch(url, timeout=20, max_bytes=settings.MAX_IMAGE_SIZE_BYTES)
    if result.status < 200 or result.status >= 300:
        raise FetchError("FILE_DOWNLOAD_FAILED", f"이미지 다운로드 실패: HTTP {result.status}")

    response_mime = result.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    requested_mime = str(file_info.get("mime_type") or "").strip().lower()
    mime = response_mime or requested_mime
    if mime not in _ALLOWED_IMAGE_MIMES:
        raise ValueError(f"지원하지 않는 이미지 형식입니다: {mime or 'unknown'}")
    return {
        "base64": base64.b64encode(result.content).decode("ascii"),
        "mime": mime,
        "filename": file_info.get("file_name") or None,
    }
