"""MediaWiki operations used by the ChatGPT MCP plugin.

This module intentionally contains no LLM calls. ChatGPT produces the proposed
wikitext; this layer reads wiki state, validates revisions, uploads files and
commits the final edit with the authenticated user's MediaWiki session.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

from app.content.images import detect_image_mime
from app.core.config import settings
from app.integrations.http import FetchError, fetch
from app.integrations.mediawiki import WikiApi, WikiApiError, WikiPermissionError, page_url

# 위키 세션이 만료됐거나 다른 계정으로 바뀌었을 때 MediaWiki가 돌려주는 오류 코드
_ASSERT_FAILURES = frozenset({"assertuserfailed", "assertnameduserfailed"})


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


def _edit(api: WikiApi, *, wiki_username: str, **params) -> dict:
    """사용자 이름 assertion을 붙여 편집한다 — 세션이 만료·교체됐으면 익명·타인 이름으로 저장하지 않는다."""
    try:
        return api.post(
            action="edit",
            token=api.token("csrf"),
            **{"assert": "user", "assertuser": wiki_username},
            **params,
        ).get("edit", {})
    except WikiApiError as exc:
        if exc.code in _ASSERT_FAILURES:
            raise WikiPermissionError(
                "위키 로그인이 만료되었거나 연결한 계정과 다릅니다. SFFWiki를 다시 연결하세요."
            ) from exc
        raise


def create_page(
    page_title: str,
    wikitext: str,
    *,
    summary: str,
    wiki_cookies: dict,
    wiki_username: str,
) -> PageSnapshot:
    if not wikitext.strip():
        raise ValueError("빈 문서는 저장할 수 없습니다.")
    api = WikiApi(cookies=wiki_cookies, timeout=20)
    result = _edit(
        api,
        wiki_username=wiki_username,
        title=page_title,
        text=wikitext,
        summary=summary,
        createonly=1,
    )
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
    wiki_username: str,
) -> PageSnapshot:
    """문서 전체를 new_wikitext로 바꾼다. 내용은 변환하지 않고 그대로 저장한다."""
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
    result = _edit(
        api,
        wiki_username=wiki_username,
        title=page_title,
        text=new_wikitext,
        summary=summary,
        baserevid=base_revision_id,
        nocreate=1,
    )
    if result.get("result") != "Success":
        raise WikiApiError(f"위키 문서 수정 실패: {result}")
    return get_page_snapshot(result.get("title") or page_title, wiki_cookies=wiki_cookies)


def download_chatgpt_image(file_info: dict) -> dict:
    """Download a ChatGPT temporary file URL and convert it to the extension image shape.

    형식은 응답 헤더·요청 mime_type이 아니라 실제 바이트(파일 시그니처)로 판별한다.
    """
    url = str(file_info.get("download_url") or "").strip()
    if not url:
        raise ValueError("이미지 download_url이 없습니다.")
    result = fetch(url, timeout=20, max_bytes=settings.MAX_IMAGE_SIZE_BYTES)
    if result.status < 200 or result.status >= 300:
        raise FetchError("FILE_DOWNLOAD_FAILED", f"이미지 다운로드 실패: HTTP {result.status}")

    mime = detect_image_mime(result.content)
    if mime is None:
        raise ValueError(
            "지원하지 않는 이미지입니다. PNG, JPEG, GIF, WEBP 파일만 올릴 수 있습니다."
        )
    return {
        "base64": base64.b64encode(result.content).decode("ascii"),
        "mime": mime,
        "filename": file_info.get("file_name") or None,
    }
