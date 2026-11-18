"""Explicit, bounded article deletion. Never mutate local publication history."""

from __future__ import annotations

from app.core.hashing import sha256_text
from app.core.titles import is_review_title
from app.integrations.mediawiki.api import WikiApi, is_logged_in
from app.integrations.mediawiki.errors import ReviewPageError, WikiApiError, WikiPermissionError

_PERMISSION_ERRORS = {
    "assertuserfailed",
    "assertnameduserfailed",
    "permissiondenied",
    "writeapidenied",
    "protectedpage",
    "blocked",
    "autoblocked",
    "badaccess-group0",
    "badaccess-groups",
}
_REJECTIONS = {"missingtitle", "nosuchpageid", "badtoken", "invalidtitle"}


def _single_page(payload: dict) -> dict:
    pages = payload.get("query", {}).get("pages", [])
    if not isinstance(pages, list) or len(pages) != 1 or not isinstance(pages[0], dict):
        raise WikiApiError("삭제 대상 조회가 불완전합니다.", code="delete_lookup_failed")
    return pages[0]


def _read_title(api: WikiApi, title: str) -> dict:
    # No redirects=1: deleting a redirect must never delete its destination.
    page = _single_page(
        api.get(
            action="query",
            titles=title,
            prop="info|revisions",
            rvprop="ids|content",
            rvslots="main",
        )
    )
    if not page.get("title") or "invalid" in page or page.get("ns") != 0:
        raise ValueError("삭제는 유효한 일반 문서 이름공간(0)의 제목만 지원합니다.")
    return page


def _creator(api: WikiApi, page_id: int) -> str:
    """The user of the page's first revision, or "" when it is hidden or unreadable."""
    page = _single_page(
        api.get(
            action="query",
            pageids=page_id,
            prop="revisions",
            rvprop="user",
            rvdir="newer",
            rvlimit=1,
        )
    )
    revision = (page.get("revisions") or [{}])[0]
    if revision.get("userhidden"):
        # Suppressed attribution can still be returned to privileged callers; treat it as
        # unknown so it never authorizes a deletion.
        return ""
    return str(revision.get("user") or "")


def delete_page(
    page_title: str,
    *,
    expected_page_id: int,
    base_revision_id: int,
    reason: str,
    wiki_cookies: dict,
    wiki_username: str,
    dry_run: bool = True,
) -> dict:
    """Check first; delete once by page ID; verify both title and ID are missing.

    action=delete has no atomic baserevid check. Never retry uncertain outcomes.
    """
    title = page_title.strip()
    if not title or any(ord(char) < 32 or char in "|#" for char in title):
        raise ValueError("문서 제목이 비었거나 허용되지 않은 문자가 있습니다.")
    if expected_page_id <= 0 or base_revision_id <= 0 or not reason.strip():
        raise ValueError("양수 page ID·revision과 삭제 사유가 필요합니다.")
    api = WikiApi(cookies=wiki_cookies, timeout=20)
    user = api.userinfo("rights")
    if not is_logged_in(user) or user.get("name") != wiki_username:
        raise WikiPermissionError("위키 로그인이 만료되었거나 연결한 계정과 다릅니다.")
    if "delete" not in user.get("rights", []):
        raise WikiPermissionError("연결된 위키 계정에 문서 삭제 권한이 필요합니다.")
    token = api.token("csrf") if not dry_run else None
    before = _read_title(api, title)
    if before.get("missing") is True:
        raise ValueError("삭제할 원본 문서가 존재하지 않습니다.")
    revision = (before.get("revisions") or [{}])[0]
    content = revision.get("slots", {}).get("main", {}).get("content")
    if not (
        isinstance(before.get("pageid"), int)
        and before["pageid"] > 0
        and isinstance(revision.get("revid"), int)
        and revision["revid"] > 0
        and isinstance(content, str)
    ):
        raise WikiApiError(
            "원본 ID·revision·본문을 확인하지 못했습니다.", code="delete_lookup_failed"
        )
    if before["pageid"] != expected_page_id or revision["revid"] != base_revision_id:
        raise ValueError("삭제 충돌: 원본 page ID·revision을 다시 조회하세요.")
    title = before["title"]
    if (is_review_title(page_title) or is_review_title(title)) and _creator(
        api, expected_page_id
    ) != wiki_username:
        # A review may be deleted only by the account that created it; a hidden creator
        # counts as someone else.
        raise ReviewPageError("review_page_not_own")
    result = {
        "dry_run": dry_run,
        "ready": True,
        "deleted": False,
        "verified": False,
        "page_title": title,
        "page_id": expected_page_id,
        "base_revision_id": base_revision_id,
        "content_sha256": sha256_text(content),
        "is_redirect": "redirect" in before,
    }
    if dry_run:
        return {**result, "status": "ready"}
    unknown = {
        **result,
        "ready": False,
        "deleted": None,
        "status": "delete_outcome_unknown",
        "error_code": "delete_outcome_unknown",
        "message": "삭제 결과를 확정하지 못했습니다. 재실행하지 말고 제목·page ID·삭제 로그를 확인하세요.",
    }
    try:
        response = api.post(
            action="delete",
            pageid=expected_page_id,
            reason=reason.strip(),
            token=token,
            watchlist="nochange",
            **{"assert": "user", "assertuser": wiki_username},
        )
    except WikiApiError as exc:
        if exc.code in _PERMISSION_ERRORS:
            raise WikiPermissionError("위키에서 문서 삭제 권한을 거부했습니다.") from exc
        if exc.code in _REJECTIONS:
            raise
        return unknown
    deletion = response.get("delete")
    if not (
        isinstance(deletion, dict)
        and deletion.get("title") == title
        and isinstance(deletion.get("logid"), int)
        and deletion["logid"] > 0
    ):
        return unknown
    unknown = {**unknown, "log_id": deletion["logid"]}
    try:
        after = _read_title(api, title)
        by_id = _single_page(api.get(action="query", pageids=expected_page_id, prop="info"))
        verified = (
            after["title"] == title
            and after.get("missing") is True
            and by_id.get("pageid") == expected_page_id
            and by_id.get("missing") is True
        )
    except (WikiApiError, ValueError):
        return unknown
    if not verified:
        return unknown
    return {
        **result,
        "ready": False,
        "deleted": True,
        "verified": True,
        "status": "deleted",
        "log_id": deletion["logid"],
    }
