"""One MediaWiki write/recovery engine for drafts and direct document submissions."""

from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import create_page, update_page


def write_candidate(
    candidate,
    attempt,
    *,
    summary,
    cookies,
    username,
    confirm,
    reconcile,
    verify=None,
    create=None,
    update=None,
):
    from app.plugin.drafts import content_hash

    marker = f"[SFFWiki {attempt['attempt_id']}]"
    prefix = summary.encode()[: 240 - len(marker.encode()) - 1].decode(errors="ignore")
    options = dict(summary=f"{prefix} {marker}", wiki_cookies=cookies, wiki_username=username)
    try:
        snapshot = (
            (create or create_page)(candidate["page_title"], candidate["wikitext"], **options)
            if candidate["mode"] == "new"
            else (update or update_page)(
                candidate["page_title"],
                candidate["wikitext"],
                base_revision_id=candidate["base_revision_id"],
                **options,
            )
        )
    except Exception:
        try:
            recovered = reconcile()
        except WikiApiError:
            recovered = None
        if recovered:
            return recovered
        raise
    if (
        type(snapshot.revision_id) is not int
        or snapshot.revision_id <= 0
        or content_hash(snapshot.wikitext) != candidate["content_hash"]
        or snapshot.page_title.replace("_", " ").strip()
        != candidate["page_title"].replace("_", " ").strip()
    ):
        raise WikiApiError(
            "게시 revision을 확인하지 못했습니다.", code="publication_unconfirmed", transient=True
        )
    if verify:
        verify(snapshot)
    return confirm(snapshot)
