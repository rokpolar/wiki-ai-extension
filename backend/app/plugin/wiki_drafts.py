"""Public shared drafts. SQLite stores immutable validation/audit checkpoints only."""

import json
import time

from app.integrations.mediawiki.native import preview as native_preview
from app.integrations.mediawiki.revisions import (
    create_page,
    find_published_revision,
    get_page_snapshot,
    update_page,
)
from app.plugin import store
from app.storage.pipeline import connect


def title_for(target):
    if not target.strip() or ":" in target or any(c in target for c in "#[]{}|\n\r"):
        raise ValueError("native_draft_target_invalid")
    return "초안:" + target.strip()


def describe(snapshot):
    return {
        "storage_backend": "mediawiki",
        "visibility": "public",
        "page_title": snapshot.page_title,
        "page_id": snapshot.page_id,
        "revision_id": snapshot.revision_id,
        "url": snapshot.url,
    }


def bind_checkpoint(draft, snapshot):
    """Link a validated audit version to the exact public source revision."""
    if snapshot.wikitext.strip() != draft["wikitext"].strip():
        raise ValueError("native_draft_content_mismatch")
    reference = {**describe(snapshot), "content_hash": draft["content_hash"]}
    with connect() as conn:
        conn.execute(
            "UPDATE drafts SET refs_json=? WHERE draft_id=?",
            (
                json.dumps({**draft["refs"], "native_draft": reference}, ensure_ascii=False),
                draft["draft_id"],
            ),
        )
    return reference


def ensure(principal, cookies, prepared, draft):
    """CAS against preparation's head; uncertain writes recover by author/marker/hash."""
    title = title_for(draft["page_title"])
    if draft.get("refs", {}).get("native_draft"):
        # A parked audit checkpoint cannot overwrite a later collaborative edit.
        return describe(assert_current(draft, cookies))
    expected = prepared.get("native_draft", {}).get("revision_id")
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM wiki_draft_writes WHERE draft_id=?", (draft["draft_id"],)
        ).fetchone()
    native = {
        **draft,
        "page_title": title,
        "mode": "edit" if expected else "new",
        "base_revision_id": expected,
    }
    if row:
        if row["status"] == "confirmed":
            saved = get_page_snapshot(title, wiki_cookies=cookies, revision_id=row["revision_id"])
        else:
            saved = find_published_revision(
                native,
                {**dict(row), "attempt_id": "native-" + draft["draft_id"]},
                wiki_cookies=cookies,
            )
            if not saved:
                raise ValueError("native_draft_write_uncertain")
    else:
        current = get_page_snapshot(title, wiki_cookies=cookies)
        if current.revision_id != expected:
            raise ValueError("native_draft_revision_conflict")
        if expected and current.wikitext.strip() == draft["wikitext"].strip():
            # MediaWiki does not create a marker revision for no-change edits.
            return bind_checkpoint(draft, current)
        binding = {
            "draft_id": draft["draft_id"],
            "content_hash": draft["content_hash"],
            "base_revision_id": expected,
            "mode": native["mode"],
            "user_id": principal.user_id,
        }
        with connect() as conn:
            conn.execute(
                "INSERT INTO wiki_draft_writes VALUES (?,?,?,?,?,NULL)",
                (draft["draft_id"], title, json.dumps(binding), time.time(), "uncertain"),
            )
        summary = "공용 제품 초안 [SFFWiki native-" + draft["draft_id"] + "]"
        options = {"summary": summary, "wiki_cookies": cookies, "wiki_username": principal.username}
        saved = (
            update_page(title, draft["wikitext"], base_revision_id=expected, **options)
            if expected
            else create_page(title, draft["wikitext"], **options)
        )
    if saved.page_title != title or store.digest(saved.wikitext.strip()) != store.digest(
        draft["wikitext"].strip()
    ):
        raise ValueError("native_draft_content_mismatch")
    reference = describe(saved)
    reference["content_hash"] = draft["content_hash"]
    with connect() as conn:
        conn.execute(
            "UPDATE wiki_draft_writes SET status='confirmed',revision_id=? WHERE draft_id=?",
            (saved.revision_id, draft["draft_id"]),
        )
        refs = {**draft["refs"], "native_draft": reference}
        conn.execute(
            "UPDATE drafts SET refs_json=? WHERE draft_id=?",
            (json.dumps(refs, ensure_ascii=False), draft["draft_id"]),
        )
    return reference


def assert_current(draft, cookies):
    ref = draft.get("refs", {}).get("native_draft")
    if not ref:
        return None
    snapshot = get_page_snapshot(ref["page_title"], wiki_cookies=cookies)
    if (
        snapshot.revision_id != ref["revision_id"]
        or snapshot.wikitext.strip() != draft["wikitext"].strip()
    ):
        raise ValueError("native_draft_revision_conflict")
    return snapshot


def preview(draft, cookies):
    source = assert_current(draft, cookies)
    current = get_page_snapshot(draft["page_title"], wiki_cookies=cookies)
    return {
        **native_preview(draft["page_title"], source.wikitext, cookies, current.revision_id),
        "native_draft": describe(source),
        "draft_id": draft["draft_id"],
        "content_hash": draft["content_hash"],
        "base_revision_id": draft["base_revision_id"],
        "current_revision_id": current.revision_id,
        "stale": "page_changed_since_draft"
        if current.revision_id != draft["base_revision_id"]
        else None,
        "validation": draft["validation"],
        "diff": "",
        "diff_changes": [],
        "diff_truncated": False,
    }
