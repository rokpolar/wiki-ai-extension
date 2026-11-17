"""Read and save ChatGPT plugin articles with revision checks. Unlike the
title-conflict/draft-replacement operations in pages.py, save only when the read revision is
current and assert the connected username. Save the supplied content unchanged.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.hashing import sha256_text
from app.core.titles import has_review_list, is_review_title
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import ReviewPageError, WikiApiError, WikiPermissionError
from app.integrations.mediawiki.urls import page_url, with_query

# MediaWiki codes for expired sessions or a changed account.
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
    content = slot["content"] if "content" in slot else revision.get("content")
    hidden = any(slot.get(flag) or revision.get(flag) for flag in ("texthidden", "textmissing"))
    if revision.get("revid") is None or content is None or hidden:
        # An existing page whose text could not be read is not an empty page: writing over it
        # would erase content nobody saw.
        raise WikiApiError(
            "문서의 현재 revision 원문을 읽지 못했습니다. 다시 읽은 뒤 진행하세요.",
            code="incomplete_revision",
            transient=True,
        )
    title = page.get("title") or page_title
    return PageSnapshot(
        page_title=title,
        exists=True,
        revision_id=int(revision["revid"]),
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
    """Edit with a username assertion and reread the saved page. Never save anonymously or as
    another user after session expiry/replacement. This is the one write-time check that
    keeps the AI off review subpages; prepare and validate do not repeat it. The only way
    past it is create_review_page, which creates a new review for the connected user.
    """
    if is_review_title(page_title):
        raise ReviewPageError()
    return _save(
        page_title,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
        failure=failure,
        **params,
    )


def _save(
    page_title: str,
    *,
    wiki_cookies: dict,
    wiki_username: str,
    failure: str,
    **params,
) -> PageSnapshot:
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
    """Create a page with createonly; the Wiki rejects an existing title."""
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


def create_review_page(
    page_title: str,
    wikitext: str,
    *,
    summary: str,
    wiki_cookies: dict,
    wiki_username: str,
) -> PageSnapshot:
    """Create a new review subpage for the connected user, from text and photos that user
    supplied. createonly means an existing review, anyone's, is never replaced; editing,
    moving and deleting reviews stay refused.
    """
    if not is_review_title(page_title):
        raise ValueError("후기 문서 제목이 아닙니다.")
    if not wikitext.strip():
        raise ValueError("빈 문서는 저장할 수 없습니다.")
    return _save(
        page_title,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
        failure="후기 문서 생성 실패",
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
    """Replace the whole page with new_wikitext only if no edit occurred since the read."""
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
    if has_review_list(current.wikitext) and not has_review_list(new_wikitext):
        raise ReviewPageError("review_list_removed")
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
