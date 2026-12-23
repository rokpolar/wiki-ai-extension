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


def _strict_int(value) -> bool:
    """An integer from the API, not a bool (JSON false/true would pass isinstance int)."""
    return type(value) is int


def _single_page(payload: dict) -> dict:
    query = payload.get("query") if isinstance(payload, dict) else None
    pages = query.get("pages") if isinstance(query, dict) else None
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


def _review_with_author(title: str) -> bool:
    """`제품/후기/<작성자>`: a review with a non-empty author part. The bare `제품/후기`
    index (with or without a trailing slash) is a review title for edit protection but
    never takes photos with it."""
    parts = str(title).replace("_", " ").split("/")
    return any(
        part == "후기" and index + 1 < len(parts) and parts[index + 1].strip()
        for index, part in enumerate(parts)
        if index
    )


def _query_all(api: WikiApi, limit_pages: int = 20, **params) -> list[dict] | None:
    """Every page entry of a query, following continuation; None if it did not finish."""
    pages: list[dict] = []
    extra: dict = {}
    for _ in range(limit_pages):
        payload = api.get(action="query", **params, **extra)
        if payload.get("warnings"):
            return None
        pages += payload.get("query", {}).get("pages", [])
        extra = payload.get("continue") or {}
        if not extra:
            return pages
    return None


def _jobs_pending(api: WikiApi) -> bool:
    """Link tables may lag while the job queue is not empty, so usage could be missing.
    Only an explicit integer zero from a clean response means they are current."""
    try:
        stats = api.get(action="query", meta="siteinfo", siprop="statistics")
    except WikiApiError:
        return True
    query = stats.get("query") if isinstance(stats, dict) else None
    statistics = query.get("statistics") if isinstance(query, dict) else None
    jobs = statistics.get("jobs") if isinstance(statistics, dict) else None
    clean = isinstance(stats, dict) and not stats.get("warnings")
    return not (clean and _strict_int(jobs) and jobs == 0)


def _file_status(api: WikiApi, file_title: str, page_id: int | None, username: str) -> dict:
    """Whether a photo on a review may go with it. Anything unclear keeps the file: it must
    be a local, non-redirect file whose every version this account uploaded, that no other
    page embeds, links to or transcludes, with no redirect to it, read in full and without
    API warnings.
    """
    status = {"file": file_title, "deletable": False}
    try:
        payload = api.get(
            action="query",
            titles=file_title,
            prop="info|imageinfo|fileusage|linkshere|redirects|transcludedin",
            iiprop="user",
            iilimit="max",
            fulimit="max",
            lhlimit="max",
            rdlimit="max",
            tilimit="max",
        )
    except WikiApiError:
        return {**status, "reason": "lookup_failed"}
    if payload.get("warnings"):
        # A warning can mean a requested property was dropped, so an empty usage list
        # would prove nothing.
        return {**status, "reason": "lookup_failed"}
    pages = payload.get("query", {}).get("pages", [])
    page = pages[0] if len(pages) == 1 else {}
    status["file"] = page.get("title") or file_title
    if "continue" in payload:
        return {**status, "reason": "incomplete_file_data"}
    lists = {
        key: page.get(key, [])
        for key in ("imageinfo", "fileusage", "linkshere", "transcludedin", "redirects")
    }
    if any(
        not isinstance(value, list) or not all(isinstance(item, dict) for item in value)
        for value in lists.values()
    ):
        return {**status, "reason": "lookup_failed"}
    versions = lists["imageinfo"]
    if page.get("missing") is True or page.get("imagerepository") != "local" or not versions:
        return {**status, "reason": "not_a_local_file"}
    if "redirect" in page or lists["redirects"]:
        return {**status, "reason": "file_redirect"}
    if any(v.get("userhidden") or v.get("user") != username for v in versions):
        return {**status, "reason": "uploaded_by_someone_else"}
    others = [
        use.get("title")
        for use in lists["fileusage"] + lists["linkshere"] + lists["transcludedin"]
        if page_id is None or use.get("pageid") != page_id
    ]
    if others:
        return {**status, "reason": "used_elsewhere", "used_by": sorted(set(others))}
    return {**status, "deletable": True, "file_page_id": page.get("pageid")}


def _review_files(api: WikiApi, page_id: int, username: str) -> list[dict]:
    """The photos a review shows, read in full before deletion removes its file links.
    Lookup failures come back as statuses, never as errors, so a preview always works."""
    try:
        pages = _query_all(api, pageids=page_id, prop="images", imlimit="max")
    except WikiApiError:
        pages = None
    if pages is None:
        return [{"file": "", "deletable": False, "reason": "incomplete_file_list"}]
    titles = [
        image["title"] for page in pages for image in page.get("images", []) if image.get("title")
    ]
    if titles and _jobs_pending(api):
        return [
            {"file": title, "deletable": False, "reason": "links_may_be_stale"} for title in titles
        ]
    return [_file_status(api, title, page_id, username) for title in titles]


def _delete_files(
    api: WikiApi, approved: list[dict], *, reason: str, token, username: str
) -> list[dict]:
    """Delete the approved photos after the page is gone, one at a time. Each is rechecked
    (job queue, then the file itself) right before its delete request and may only drop
    out, never be added. MediaWiki has no conditional delete, so a reupload in the moment
    between the recheck and the request cannot be excluded. Links to the photo through
    Special:Redirect/file or Special:FilePath are not recorded by MediaWiki, so, like links
    from other sites, they cannot be seen.
    """
    reports = []
    for status in approved:
        try:
            reports.append(_delete_one(api, status, reason=reason, token=token, username=username))
        except Exception:  # noqa: BLE001 - the page is already gone; report, never lose results
            reports.append(
                {"file": status["file"], "deleted": None, "reason": "delete_outcome_unknown"}
            )
    return reports


def _delete_one(api: WikiApi, status: dict, *, reason: str, token, username: str) -> dict:
    """Recheck and delete one approved photo, and report it."""
    name = status["file"]
    if _jobs_pending(api):
        return {"file": name, "deleted": False, "reason": "links_may_be_stale"}
    # The review is gone by now, so any usage row at all keeps the photo.
    current = _file_status(api, name, None, username)
    if not current["deletable"]:
        return {**current, "deleted": False}
    if current.get("file_page_id") != status["file_page_id"]:
        return {"file": name, "deleted": False, "reason": "file_changed"}
    try:
        response = api.post(
            action="delete",
            pageid=status["file_page_id"],
            reason=f"{reason} (후기 문서와 함께 삭제)",
            token=token,
            watchlist="nochange",
            **{"assert": "user", "assertuser": username},
        )
    except WikiApiError as exc:
        if exc.code in _PERMISSION_ERRORS | _REJECTIONS:
            return {"file": name, "deleted": False, "reason": exc.code}
        return {"file": name, "deleted": None, "reason": "delete_outcome_unknown"}
    deletion = response.get("delete") if isinstance(response, dict) else None
    if not isinstance(deletion, dict):
        deletion = {}
    if deletion.get("scheduled"):
        return {"file": name, "deleted": None, "reason": "delete_scheduled"}
    if (
        deletion.get("title") == name
        and _strict_int(deletion.get("logid"))
        and deletion["logid"] > 0
    ):
        return {"file": name, "deleted": True, "log_id": deletion["logid"]}
    return {"file": name, "deleted": None, "reason": "delete_outcome_unknown"}


def delete_page(
    page_title: str,
    *,
    expected_page_id: int,
    base_revision_id: int,
    reason: str,
    wiki_cookies: dict,
    wiki_username: str,
    dry_run: bool = True,
    delete_file_ids: list[int] | None = None,
) -> dict:
    """Check first; delete once by page ID; verify both title and ID are missing.

    action=delete has no atomic baserevid check. Never retry uncertain outcomes.
    A review's dry run lists its photos. delete_file_ids names the photos the user agreed
    to delete with it (file page IDs from that dry run); only those, and only while still
    eligible, are deleted after the page.
    """
    title = page_title.strip()
    if not title or any(ord(char) < 32 or char in "|#" for char in title):
        raise ValueError("문서 제목이 비었거나 허용되지 않은 문자가 있습니다.")
    if expected_page_id <= 0 or base_revision_id <= 0 or not reason.strip():
        raise ValueError("양수 page ID, revision과 삭제 사유가 필요합니다.")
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
            "원본 ID, revision, 본문을 확인하지 못했습니다.", code="delete_lookup_failed"
        )
    if before["pageid"] != expected_page_id or revision["revid"] != base_revision_id:
        raise ValueError("삭제 충돌: 원본 page ID, revision을 다시 조회하세요.")
    title = before["title"]
    review = is_review_title(page_title) or is_review_title(title)
    if review and _creator(api, expected_page_id) != wiki_username:
        # A review may be deleted only by the account that created it; a hidden creator
        # counts as someone else.
        raise ReviewPageError("review_page_not_own")
    wanted = sorted(set(delete_file_ids or []))
    with_photos = review and _review_with_author(title)
    if wanted and (dry_run or not with_photos):
        raise ValueError(
            "delete_file_ids는 작성자가 있는 후기 문서를 실제로 지울 때, 미리 확인에서 받은 "
            "사진 ID로만 쓸 수 있습니다."
        )
    # Read before deleting: the page's file links disappear with it. A page-only delete
    # skips the scan so a slow photo lookup cannot block it.
    files = (
        _review_files(api, expected_page_id, wiki_username)
        if with_photos and (dry_run or wanted)
        else None
    )
    approved = []
    if wanted:
        eligible = {f.get("file_page_id"): f for f in files or [] if f["deletable"]}
        missing = [file_id for file_id in wanted if file_id not in eligible]
        if missing:
            raise ValueError(
                f"사진 {missing}은(는) 지금 함께 지울 수 없습니다. 미리 확인을 다시 하세요."
            )
        approved = [eligible[file_id] for file_id in wanted]
        # The photo scan takes time; the review must still be the revision the user approved
        # when its delete request goes out.
        again = _read_title(api, title)
        latest = (again.get("revisions") or [{}])[0]
        if (
            again.get("missing") is True
            or again.get("pageid") != expected_page_id
            or latest.get("revid") != base_revision_id
        ):
            raise ValueError(
                "삭제 충돌: 사진을 확인하는 동안 후기 문서가 바뀌었습니다. 다시 조회하세요."
            )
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
        **({"files": files} if files is not None and dry_run else {}),
    }
    if dry_run:
        return {**result, "status": "ready"}
    unknown = {
        **result,
        "ready": False,
        "deleted": None,
        "status": "delete_outcome_unknown",
        "error_code": "delete_outcome_unknown",
        "message": "삭제 결과를 확정하지 못했습니다. 재실행하지 말고 제목, page ID, 삭제 로그를 확인하세요.",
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
        and _strict_int(deletion.get("logid"))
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
    if approved:
        done["file_deletions"] = _delete_files(
            api, approved, reason=reason.strip(), token=token, username=wiki_username
        )
    return done
