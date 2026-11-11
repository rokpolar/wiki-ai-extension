"""revision을 확인하며 문서를 읽고 저장한다 (ChatGPT 플러그인용).

`pages.py`의 저장 함수는 제목 충돌 정책과 초안 대체를 쓰는 문서 작업용이다. 여기 함수는
읽은 revision이 그대로일 때만 저장하고, 연결한 사용자 이름을 assertion으로 붙인다.
내용은 바꾸지 않고 받은 그대로 저장한다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.hashing import sha256_text
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.urls import page_url, with_query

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
    page_id: int | None = None
    namespace: int | None = 0


def get_page_snapshot(
    page_title: str, *, wiki_cookies: dict | None = None, revision_id: int | None = None
) -> PageSnapshot:
    api = WikiApi(cookies=wiki_cookies, timeout=15)
    target = {"revids": revision_id} if revision_id is not None else {"titles": page_title}
    payload = api.get(
        action="query",
        prop="revisions|info",
        inprop="url",
        **target,
        rvprop="ids|timestamp|content",
        rvslots="main",
    )
    pages = payload.get("query", {}).get("pages", [])
    page = pages[0] if pages else {}
    if page.get("missing") is True or page.get("pageid") is None:
        return PageSnapshot(
            page.get("title") or page_title,
            False,
            None,
            None,
            "",
            page_url(page_title),
            namespace=page.get("ns"),
        )

    revision = (page.get("revisions") or [{}])[0]
    if revision_id is not None and revision.get("revid") != revision_id:
        raise WikiApiError(
            "요청한 게시 revision을 조회하지 못했습니다.",
            code="publication_unconfirmed",
            transient=True,
        )
    slot = (revision.get("slots") or {}).get("main") or {}
    content = slot.get("content") or revision.get("content") or ""
    title = page.get("title") or page_title
    return PageSnapshot(
        page_title=title,
        exists=True,
        revision_id=int(revision["revid"]) if revision.get("revid") is not None else None,
        revision_timestamp=revision.get("timestamp"),
        wikitext=content,
        url=with_query(page.get("fullurl") or page_url(title), oldid=revision_id),
        page_id=page.get("pageid"),
        namespace=page.get("ns"),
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
        if exc.code in _ASSERT_FAILURES | {
            "permissiondenied",
            "protectedpage",
            "blocked",
            "autoblocked",
            "noedit",
        }:
            raise WikiPermissionError(
                "위키 로그인이 만료되었거나 연결한 계정과 다릅니다. SFFWiki를 다시 연결하세요."
            ) from exc
        raise
    if result.get("result") != "Success":
        raise WikiApiError(f"{failure}: {result}")
    revision_id = result.get("newrevid") or (
        result.get("oldrevid") if "nochange" in result else None
    )
    if revision_id is None and "nochange" in result:
        # MediaWiki 1.45 may omit both revision keys for a successful no-op.
        current = get_page_snapshot(page_title, wiki_cookies=wiki_cookies)
        if current.exists and current.wikitext.strip() == str(params.get("text", "")).strip():
            return current
    if not isinstance(revision_id, int) or revision_id <= 0:
        raise WikiApiError(
            "편집 응답에 확정 revision이 없습니다.", code="publication_unconfirmed", transient=True
        )
    return get_page_snapshot(
        result.get("title") or page_title, wiki_cookies=wiki_cookies, revision_id=revision_id
    )


def find_published_revision(
    draft: dict, attempt: dict, *, wiki_cookies: dict | None
) -> PageSnapshot | None:
    """Recover only a revision carrying our approved attempt marker and verified author/content."""
    bound = json.loads(attempt["binding_json"])
    if (
        bound.get("subject_id", bound.get("draft_id"))
        != draft.get("subject_id", draft.get("draft_id"))
        or bound["content_hash"] != draft["content_hash"]
    ):
        return None
    api = WikiApi(cookies=wiki_cookies, timeout=15)
    start = datetime.fromtimestamp(attempt["created_at"] - 2, UTC).isoformat()
    marker = f"[SFFWiki {attempt['attempt_id']}]"
    continuation = {}
    for _ in range(10):
        payload = api.get(
            action="query",
            prop="revisions",
            titles=draft["page_title"],
            rvprop="ids|timestamp|user|userid|comment|content",
            rvslots="main",
            rvdir="newer",
            rvstart=start,
            rvlimit=100,
            **continuation,
        )
        for page in payload.get("query", {}).get("pages", []):
            for revision in page.get("revisions", []):
                text = (
                    revision.get("slots", {}).get("main", {}).get("content")
                    or revision.get("content")
                    or ""
                )
                parent = bound["base_revision_id"] if bound["mode"] == "edit" else 0
                if (
                    revision.get("userid") == bound["user_id"]
                    and revision.get("parentid") == parent
                    and str(revision.get("comment", "")).endswith(marker)
                    and sha256_text(text.strip()) == bound["content_hash"]
                    and isinstance(revision.get("revid"), int)
                    and revision["revid"] > 0
                ):
                    return PageSnapshot(
                        page.get("title") or draft["page_title"],
                        True,
                        revision["revid"],
                        revision.get("timestamp"),
                        text,
                        with_query(
                            page_url(page.get("title") or draft["page_title"]),
                            oldid=revision["revid"],
                        ),
                        page.get("pageid"),
                        page.get("ns"),
                    )
        continuation = payload.get("continue") or {}
        if not continuation:
            break
    return None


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
