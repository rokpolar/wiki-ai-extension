"""revision을 확인하며 문서를 읽고 저장한다 (ChatGPT 플러그인용).

`pages.py`의 저장 함수는 제목 충돌 정책과 초안 대체를 쓰는 문서 작업용이다. 여기 함수는
읽은 revision이 그대로일 때만 저장하고, 연결한 사용자 이름을 assertion으로 붙인다.
내용은 바꾸지 않고 받은 그대로 저장한다.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.urls import page_url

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


def _edit(
    page_title: str,
    *,
    wiki_cookies: dict,
    wiki_username: str,
    failure: str,
    **params,
) -> PageSnapshot:
    """사용자 이름 assertion을 붙여 편집하고 저장된 문서를 다시 읽는다.

    세션이 만료·교체됐으면 익명이나 다른 사람 이름으로 저장하지 않는다.
    """
    api = WikiApi(cookies=wiki_cookies, timeout=20)
    try:
        result = api.post(
            action="edit",
            token=api.token("csrf"),
            title=page_title,
            **{"assert": "user", "assertuser": wiki_username},
            **params,
        ).get("edit", {})
    except WikiApiError as exc:
        if exc.code in _ASSERT_FAILURES:
            raise WikiPermissionError(
                "위키 로그인이 만료되었거나 연결한 계정과 다릅니다. SFFWiki를 다시 연결하세요."
            ) from exc
        raise
    if result.get("result") != "Success":
        raise WikiApiError(f"{failure}: {result}")
    return get_page_snapshot(result.get("title") or page_title, wiki_cookies=wiki_cookies)


def create_page(
    page_title: str,
    wikitext: str,
    *,
    summary: str,
    wiki_cookies: dict,
    wiki_username: str,
) -> PageSnapshot:
    """새 문서를 만든다. 같은 제목 문서가 이미 있으면 위키가 거부한다(createonly)."""
    if not wikitext.strip():
        raise ValueError("빈 문서는 저장할 수 없습니다.")
    return _edit(
        page_title,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
        failure="위키 문서 생성 실패",
        text=wikitext,
        summary=summary,
        createonly=1,
    )


def update_page(
    page_title: str,
    new_wikitext: str,
    *,
    base_revision_id: int,
    summary: str,
    wiki_cookies: dict,
    wiki_username: str,
) -> PageSnapshot:
    """문서 전체를 new_wikitext로 바꾼다. 읽은 뒤 다른 편집이 있었으면 저장하지 않는다."""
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
    return _edit(
        page_title,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
        failure="위키 문서 수정 실패",
        text=new_wikitext,
        summary=summary,
        baserevid=base_revision_id,
        nocreate=1,
    )
