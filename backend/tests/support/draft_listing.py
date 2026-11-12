"""Shared draft listing test support."""

from copy import deepcopy

import app.drafts.store as draft_store


def copy_draft(draft, *, title, owner="alice", parent="", text=None):
    row = {
        key: deepcopy(draft[key])
        for key in (
            "page_title",
            "mode",
            "template_name",
            "wikitext",
            "content_hash",
            "base_revision_id",
            "policy_version",
            "schema_version",
            "validation",
            "refs",
        )
    }
    row.update(page_title=title, owner=owner)
    if text is not None:
        from app.core.hashing import content_hash

        row.update(wikitext=text, content_hash=content_hash(text))
    return draft_store.save_draft(
        row, source_draft_id=parent, expected_content_hash=draft["content_hash"] if parent else ""
    )
