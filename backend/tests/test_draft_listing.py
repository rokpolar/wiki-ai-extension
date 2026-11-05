from copy import deepcopy

import pytest

from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import draft_listing, draft_management, publication_store, store, workflow
from app.plugin.principal import DraftPrincipal
from tests.publication_helpers import record_publication
from tests.test_draft_publication import PRINCIPAL, approved, prepared
from tests.test_record_contract import case_record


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
        from app.plugin.drafts import content_hash

        row.update(wikitext=text, content_hash=content_hash(text))
    return store.save_draft(
        row, source_draft_id=parent, expected_content_hash=draft["content_hash"] if parent else ""
    )


def test_list_keyset_filters_summary_and_account_isolation(monkeypatch):
    _, base = prepared(monkeypatch)
    rows = [copy_draft(base, title=f"Case {number:02}") for number in range(23)]
    copy_draft(base, title="Other user", owner="bob")
    monkeypatch.setattr(
        draft_listing,
        "_live",
        lambda rows, cookies: {
            row["page_title"]: PageSnapshot(row["page_title"], False, None, None, "", "u")
            for row in rows
        },
    )
    first = draft_listing.list_drafts(PRINCIPAL, {}, title="Case", limit=20)
    second = draft_listing.list_drafts(
        PRINCIPAL, {}, title="Case", cursor=first["next_cursor"], limit=20
    )
    assert len(first["drafts"]) == 20 and len(second["drafts"]) == 3
    assert len({row["draft_id"] for row in first["drafts"] + second["drafts"]}) == 23
    assert all("wikitext" not in row and row["completed"] is False for row in first["drafts"])
    assert all(row["stale"] is False for row in first["drafts"])
    with pytest.raises(ValueError, match="invalid_cursor"):
        draft_listing.list_drafts(PRINCIPAL, {}, title="different", cursor=first["next_cursor"])
    stranger = DraftPrincipal("bob", "test-wiki", 2, "other-account")
    with pytest.raises(ValueError, match="invalid_cursor"):
        draft_listing.list_drafts(stranger, {}, title="Case", cursor=first["next_cursor"])
    assert len(draft_listing.list_drafts(stranger, {})["drafts"]) == 1
    record_publication(rows[0], 101, "fixture")
    published = draft_listing.list_drafts(PRINCIPAL, {}, completed=True)
    assert [row["draft_id"] for row in published["drafts"]] == [rows[0]["draft_id"]]
    assert published["drafts"][0]["published_revision_id"] == 101
    assert (
        len(
            draft_listing.list_drafts(PRINCIPAL, {}, title="Case", sort="title_asc", limit=100)[
                "drafts"
            ]
        )
        == 23
    )
    assert draft_listing.list_drafts(PRINCIPAL, {}, created_before="2000-01-01")["drafts"] == []
    assert draft_listing.list_drafts(PRINCIPAL, {}, status="failed")["drafts"] == []
    assert draft_listing.list_drafts(PRINCIPAL, {}, mode="edit")["drafts"] == []
    with pytest.raises(ValueError, match="invalid_list_filter"):
        draft_listing.list_drafts(PRINCIPAL, {}, limit=101)


def test_list_wiki_failure_is_unknown_not_falsely_fresh(monkeypatch):
    _, base = prepared(monkeypatch)
    monkeypatch.setattr(draft_listing, "_live", lambda rows, cookies: {})
    item = draft_listing.list_drafts(PRINCIPAL, {})["drafts"][0]
    assert item["draft_id"] == base["draft_id"] and item["stale"] is None


@pytest.mark.parametrize(
    "column,after,before",
    [
        ("created_at", "created_after", "created_before"),
        ("updated_at", "updated_after", "updated_before"),
    ],
)
def test_date_only_upper_bound_includes_entire_day_but_timestamps_stay_inclusive(
    monkeypatch, column, after, before
):
    from datetime import datetime

    _, base = prepared(monkeypatch)
    monkeypatch.setattr(draft_listing, "_live", lambda rows, cookies: {})
    times = [
        "2020-02-28T23:59:59+00:00",
        "2020-02-29T00:00:00+00:00",
        "2020-02-29T12:00:00+00:00",
        "2020-02-29T23:59:59.999+00:00",
        "2020-03-01T00:00:00+00:00",
    ]
    ids = []
    for index, stamp in enumerate(times):
        row = copy_draft(base, title=f"Date case {index}")
        ids.append(row["draft_id"])
        with store.connect() as conn:
            conn.execute(
                f"UPDATE drafts SET {column}=? WHERE draft_id=?",
                (datetime.fromisoformat(stamp).timestamp(), row["draft_id"]),
            )
    whole_day = draft_listing.list_drafts(
        PRINCIPAL, {}, **{after: "2020-02-29", before: "2020-02-29"}
    )
    assert {row["draft_id"] for row in whole_day["drafts"]} == set(ids[1:4])
    until_noon = draft_listing.list_drafts(
        PRINCIPAL, {}, **{after: "2020-02-29", before: "2020-02-29T12:00:00+00:00"}
    )
    assert {row["draft_id"] for row in until_noon["drafts"]} == set(ids[1:3])


@pytest.mark.parametrize("sort", list(draft_listing.SORTS))
def test_listing_uses_owner_sort_index_and_does_not_read_wikitext(monkeypatch, sort):
    from contextlib import contextmanager

    from app.storage import catalog, pipeline

    prepared(monkeypatch)
    statements = []

    @contextmanager
    def traced():
        with pipeline.connect() as conn:
            conn.set_trace_callback(statements.append)
            yield conn

    monkeypatch.setattr(catalog, "connect", traced)
    monkeypatch.setattr(draft_listing, "_live", lambda rows, cookies: {})
    draft_listing.list_drafts(PRINCIPAL, {}, sort=sort)
    query = next(sql for sql in statements if "SELECT d.draft_id,d.owner" in sql)
    assert "wikitext" not in query and "d.*" not in query
    with pipeline.connect() as conn:
        plan = [row["detail"] for row in conn.execute("EXPLAIN QUERY PLAN " + query)]
    assert any("SEARCH d USING INDEX draft_owner_" in detail for detail in plan)
    assert not any("TEMP B-TREE" in detail or "SCAN d " in detail for detail in plan)


def test_owner_ranges_merge_account_aliases_and_exclude_rebound_username(monkeypatch):
    _, base = prepared(monkeypatch)
    historical = [copy_draft(base, title=f"Historical {i}", owner="old_alice") for i in range(3)]
    copy_draft(base, title="Other account", owner="bob")
    with store.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO draft_owner_accounts VALUES (?,?,?,?)",
            ("old_alice", PRINCIPAL.wiki_id, PRINCIPAL.user_id, PRINCIPAL.account_id),
        )
        conn.execute(
            "INSERT OR REPLACE INTO draft_owner_accounts VALUES (?,?,?,?)",
            ("alice", PRINCIPAL.wiki_id, 99, "different-account"),
        )
    monkeypatch.setattr(draft_listing, "_live", lambda rows, cookies: {})
    first = draft_listing.list_drafts(PRINCIPAL, {}, limit=2, sort="title_asc")
    second = draft_listing.list_drafts(
        PRINCIPAL, {}, limit=2, sort="title_asc", cursor=first["next_cursor"]
    )
    rows = first["drafts"] + second["drafts"]
    assert [row["draft_id"] for row in rows] == [row["draft_id"] for row in historical]
    assert second["next_cursor"] is None


def test_version_reuses_identical_parent_and_preserves_full_family(monkeypatch):
    _, base = prepared(monkeypatch)
    same = copy_draft(base, title=base["page_title"], parent=base["draft_id"])
    assert same["already"] and same["draft_id"] == base["draft_id"]
    child = copy_draft(
        base,
        title=base["page_title"],
        parent=base["draft_id"],
        text=base["wikitext"] + "\n새 문장이다.",
    )
    grandchild = copy_draft(
        child,
        title=base["page_title"],
        parent=child["draft_id"],
        text=child["wikitext"] + "\n추가 문장이다.",
    )
    family = draft_management.detail(PRINCIPAL, grandchild["draft_id"], {})["versions"]
    assert {row["draft_id"] for row in family} == {
        base["draft_id"],
        child["draft_id"],
        grandchild["draft_id"],
    }
    assert store.get_draft(base["draft_id"], "alice")["wikitext"] == base["wikitext"]


def test_published_record_metadata_changes_keep_publication_checkpoint(monkeypatch):
    _, draft = prepared(monkeypatch)
    record = case_record()
    saved = store.save_product_record(
        "alice", record, wiki_title=draft["page_title"], wiki_revision_id=None, infobox_hash=None
    )
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO draft_products VALUES (?,?,?,?)",
            (draft["draft_id"], "alice", record["product_id"], saved["record_hash"]),
        )
    attempt, _ = publication_store.claim(draft, PRINCIPAL, approved(draft))
    altered = deepcopy(record)
    altered["fields"]["volume"]["value"] = 12
    blocked = store.save_product_record(
        "alice",
        altered,
        wiki_title=None,
        wiki_revision_id=None,
        infobox_hash=None,
        expected_record_hash=saved["record_hash"],
    )
    assert blocked["error_code"] == "publication_in_progress"
    publication_store.confirm(draft, attempt, 101, "web")
    current = store.get_product_record(record["product_id"], "alice")
    assert current["record_hash"] != saved["record_hash"] and current["wiki_revision_id"] == 101
    status = workflow.status("alice", record["product_id"], wiki_cookies={})
    assert status["outcome"] == "published" and status["publication"]["revision_id"] == 101
    assert len(store.record_history(record["product_id"], "alice")) == 2
    assert (
        draft_management.detail(PRINCIPAL, draft["draft_id"], {})["publication"]["revision_id"]
        == 101
    )


def test_list_batches_wiki_titles_and_filters_category(monkeypatch):
    from app.plugin import drafts

    _, base = prepared(monkeypatch)
    record = case_record()
    saved = store.save_product_record(
        "alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None
    )
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO draft_products VALUES (?,?,?,?)",
            (base["draft_id"], "alice", record["product_id"], saved["record_hash"]),
        )
    calls = []

    class Api:
        def __init__(self, **kw):
            pass

        def get(self, **kw):
            assert "rvlimit" not in kw, "MediaWiki forbids rvlimit on multi-title queries"
            calls.append(kw)
            return {"query": {"pages": [{"title": base["page_title"], "missing": True}]}}

    monkeypatch.setattr(draft_listing, "WikiApi", Api)
    listing = draft_listing.list_drafts(PRINCIPAL, {}, category="case")
    assert len(listing["drafts"]) == 1 and listing["drafts"][0]["stale"] is False
    assert len(calls) == 1 and calls[0]["rvprop"] == "ids"
    assert drafts.content_hash(base["wikitext"]) == base["content_hash"]
