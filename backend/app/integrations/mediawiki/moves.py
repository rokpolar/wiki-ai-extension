"""Bounded article moves. No local Record, Draft or publication history writes."""

from __future__ import annotations

from app.core.hashing import sha256_text
from app.core.titles import is_review_title
from app.integrations.mediawiki.api import WikiApi, is_logged_in
from app.integrations.mediawiki.errors import ReviewPageError, WikiApiError, WikiPermissionError
from app.integrations.mediawiki.urls import page_url

_PERMISSION_ERRORS = {
    "assertuserfailed",
    "assertnameduserfailed",
    "permissiondenied",
    "protectedpage",
    "cantmove",
    "cantmove-titleprotected",
    "blocked",
    "autoblocked",
    "badaccess-group0",
}
_REJECTIONS = {
    "articleexists",
    "missingtitle",
    "nosuchpageid",
    "badtoken",
    "selfmove",
    "invalidtitle",
}


def _title(value: str) -> str:
    value = value.strip()
    if not value or any(ord(char) < 32 or char in "|#" for char in value):
        raise ValueError("문서 제목이 비었거나 허용되지 않은 문자가 있습니다.")
    return value


def _read(api: WikiApi, title: str) -> dict:
    # Never resolve redirects: an alias is not the source article or a free destination.
    payload = api.get(
        action="query",
        titles=title,
        prop="info|revisions",
        rvprop="ids|content",
        rvslots="main",
    )
    pages = payload.get("query", {}).get("pages", [])
    if len(pages) != 1 or not pages[0].get("title") or "invalid" in pages[0]:
        raise WikiApiError("문서 정보를 확인하지 못했습니다.", code="move_preflight_failed")
    page = pages[0]
    if page.get("ns") != 0:
        raise ValueError("페이지 이동은 일반 문서 이름공간(0)에서만 지원합니다.")
    return page


def _revision(page: dict) -> tuple[int, str]:
    revision = (page.get("revisions") or [{}])[0]
    content = revision.get("slots", {}).get("main", {}).get("content")
    if not (
        isinstance(page.get("pageid"), int)
        and page["pageid"] > 0
        and isinstance(revision.get("revid"), int)
        and revision["revid"] > 0
        and isinstance(content, str)
    ):
        raise WikiApiError(
            "원본 revision, 본문을 확인하지 못했습니다.", code="move_preflight_failed"
        )
    return revision["revid"], sha256_text(content)


def move_page(
    page_title: str,
    new_title: str,
    *,
    expected_page_id: int,
    base_revision_id: int,
    reason: str,
    wiki_cookies: dict,
    wiki_username: str,
    dry_run: bool = True,
) -> dict:
    """Preflight by default; one explicit move POST, then independent read-back.

    MediaWiki has no baserevid condition for action=move. Checks are preflight,
    not an atomic lock against other editors. Never retry an uncertain write.
    """
    source, target = _title(page_title), _title(new_title)
    if is_review_title(source) or is_review_title(target):
        raise ReviewPageError()
    if expected_page_id <= 0 or base_revision_id <= 0 or not reason.strip():
        raise ValueError("양수 page ID, revision과 이동 사유가 필요합니다.")
    api = WikiApi(cookies=wiki_cookies, timeout=20)
    user = api.userinfo("rights")
    if not is_logged_in(user) or user.get("name") != wiki_username:
        raise WikiPermissionError("위키 로그인이 만료되었거나 연결한 계정과 다릅니다.")
    if not {"edit", "move"}.issubset(user.get("rights", [])):
        raise WikiPermissionError("위키 편집, 페이지 이동 권한이 필요합니다.")
    # Token retrieval precedes the last preflight reads. It is not a write.
    token = api.token("csrf") if not dry_run else None
    before, destination = _read(api, source), _read(api, target)
    source, target = before["title"], destination["title"]
    if source == target:
        raise ValueError("원본과 대상 제목이 같습니다(위키 정규화 기준).")
    if before.get("missing") is True:
        raise ValueError("원본 문서가 존재하지 않습니다.")
    if "redirect" in before:
        raise ValueError("리다이렉트가 아닌 실제 원본 문서를 지정하세요.")
    revision, content_hash = _revision(before)
    if before["pageid"] != expected_page_id or revision != base_revision_id:
        raise ValueError("이동 충돌: 원본 page ID, revision을 다시 조회하세요.")
    if destination.get("missing") is not True:
        raise ValueError("대상 제목이 이미 존재합니다. 리다이렉트도 덮어쓰지 않습니다.")
    result = {
        "dry_run": dry_run,
        "ready": True,
        "moved": False,
        "verified": False,
        "from_title": source,
        "to_title": target,
        "page_id": expected_page_id,
        "base_revision_id": base_revision_id,
        "content_sha256": content_hash,
        "url": page_url(target),
        "redirect_required": True,
    }
    if dry_run:
        return {**result, "status": "ready"}

    unknown = {
        **result,
        "ready": False,
        "moved": None,
        "status": "move_outcome_unknown",
        "error_code": "move_outcome_unknown",
        "message": "이동 결과를 확정하지 못했습니다. 재실행하지 말고 두 제목, page ID, 이동 로그를 확인하세요.",
    }
    try:
        response = api.post(
            action="move",
            fromid=expected_page_id,
            to=target,
            reason=reason.strip(),
            token=token,
            watchlist="nochange",
            **{"assert": "user", "assertuser": wiki_username},
        )
    except WikiApiError as exc:
        if exc.code in _PERMISSION_ERRORS:
            raise WikiPermissionError("위키에서 페이지 이동 권한을 거부했습니다.") from exc
        if exc.code in _REJECTIONS:
            raise
        # An internal API error may occur after the move was committed, too.
        return unknown
    moved = response.get("move")
    if not isinstance(moved, dict) or moved.get("from") != source or moved.get("to") != target:
        return unknown
    try:
        after, redirect = _read(api, target), _read(api, source)
        after_revision, after_hash = _revision(after)
        resolved = api.get(action="query", titles=source, redirects=1, prop="info")
        query = resolved.get("query", {})
        resolved_pages = query.get("pages", [])
        redirect_links = query.get("redirects", [])
        verified = (
            after["title"] == target
            and redirect["title"] == source
            and after.get("pageid") == expected_page_id
            and after_hash == content_hash
            and "redirect" not in after
            and "redirect" in redirect
            and len(resolved_pages) == 1
            and resolved_pages[0].get("pageid") == expected_page_id
            and any(
                link.get("from") == source and link.get("to") == target for link in redirect_links
            )
        )
    except (WikiApiError, ValueError):
        return unknown
    if not verified:
        return unknown
    return {
        **result,
        "ready": False,
        "moved": True,
        "verified": True,
        "status": "moved",
        "revision_id": after_revision,
        "redirect_created": True,
    }
