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


def _file_status(api: WikiApi, file_title: str, page_id: int, username: str) -> dict:
    """Whether a file on a review may go with it: a local file every version of which this
    account uploaded, and that no other page uses. Anything unclear keeps the file.
    """
    page = _single_page(
        api.get(
            action="query",
            titles=file_title,
            prop="imageinfo|fileusage",
            iiprop="user",
            iilimit="max",
            fulimit="max",
        )
    )
    status = {"file": page.get("title") or file_title, "deletable": False}
    versions = page.get("imageinfo") or []
    if page.get("missing") is True or page.get("imagerepository") != "local" or not versions:
        return {**status, "reason": "not_a_local_file"}
    if any(v.get("userhidden") or v.get("user") != username for v in versions):
        return {**status, "reason": "uploaded_by_someone_else"}
    if "continue" in page or any(u.get("pageid") != page_id for u in page.get("fileusage", [])):
        others = [u.get("title") for u in page.get("fileusage", []) if u.get("pageid") != page_id]
        return {**status, "reason": "used_elsewhere", "used_by": others}
    return {**status, "deletable": True, "file_page_id": page.get("pageid")}


def _review_files(api: WikiApi, page_id: int, username: str) -> list[dict]:
    """The files a review shows, read before deletion removes its file links."""
    page = _single_page(api.get(action="query", pageids=page_id, prop="images", imlimit="max"))
    return [
        _file_status(api, image["title"], page_id, username)
        for image in page.get("images", [])
        if image.get("title")
    ]


def _delete_files(
    api: WikiApi, files: list[dict], *, reason: str, token, username: str
) -> list[dict]:
    """Delete the review's eligible files after the page itself is gone, one at a time,
    rechecking each first; a failure on one keeps the rest going and is reported.
    """
    reports = []
    for status in files:
        if not status["deletable"]:
            reports.append({**status, "deleted": False})
            continue
        try:
            current = _file_status(api, status["file"], -1, username)
            if not current["deletable"] or current.get("file_page_id") != status["file_page_id"]:
                reports.append({**current, "deleted": False})
                continue
            response = api.post(
                action="delete",
                pageid=status["file_page_id"],
                reason=f"{reason} (후기 문서와 함께 삭제)",
                token=token,
                watchlist="nochange",
                **{"assert": "user", "assertuser": username},
            )
            deletion = response.get("delete") or {}
            deleted = isinstance(deletion.get("logid"), int) and deletion["logid"] > 0
            reports.append(
                {
                    "file": status["file"],
                    "deleted": deleted,
                    **(
                        {"log_id": deletion["logid"]}
                        if deleted
                        else {"reason": "delete_unconfirmed"}
                    ),
                }
            )
        except (WikiApiError, ValueError) as exc:
            reports.append(
                {
                    "file": status["file"],
                    "deleted": False,
                    "reason": getattr(exc, "code", "") or "delete_failed",
                }
            )
    return reports


def delete_page(
    page_title: str,
    *,
    expected_page_id: int,
    base_revision_id: int,
    reason: str,
    wiki_cookies: dict,
    wiki_username: str,
    dry_run: bool = True,
    delete_files: bool = False,
) -> dict:
    """Check first; delete once by page ID; verify both title and ID are missing.

    action=delete has no atomic baserevid check. Never retry uncertain outcomes.
    For a review page the result lists its files; with delete_files the eligible ones
    (uploaded only by this account, used nowhere else) are deleted after the page.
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
    review = is_review_title(page_title) or is_review_title(title)
    if review and _creator(api, expected_page_id) != wiki_username:
        # A review may be deleted only by the account that created it; a hidden creator
        # counts as someone else.
        raise ReviewPageError("review_page_not_own")
    if delete_files and not review:
        raise ValueError("delete_files는 후기 문서를 지울 때만 쓸 수 있습니다.")
    # Read before deleting: the page's file links disappear with it.
    files = _review_files(api, expected_page_id, wiki_username) if review else None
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
        **({"files": files} if files is not None else {}),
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
    done = {
        **result,
        "ready": False,
        "deleted": True,
        "verified": True,
        "status": "deleted",
        "log_id": deletion["logid"],
    }
    if delete_files and files:
        done["file_deletions"] = _delete_files(
            api, files, reason=reason.strip(), token=token, username=wiki_username
        )
    return done
