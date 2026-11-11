"""Work and draft reconciliation on a temporary ledger with an isolated page reader."""

import json
import time

import pytest

from app.cli import work_reconcile
from app.collection import dataset, queue, reconcile
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.integrations.mediawiki.errors import WikiUnavailableError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import drafts, store

KEY = "cpu:intel:corei512400"
TITLE = "Intel Core i5-12400"
OWNER = "alice"


def page(revision=50, *, exists=True):
    return PageSnapshot(TITLE, exists, revision if exists else None, None, "공개 문서", "", 7, 0)


def reader(result):
    def read(_title):
        if isinstance(result, Exception):
            raise result
        return result

    return read


def seed(*, state="awaiting_approval", ledger=30, mode="new", key=KEY, workflow="gallery"):
    text = "{{CPU|이름=Intel Core i5-12400}}\n오래된 초안이다."
    draft = store.save_draft(
        dict(
            owner=OWNER,
            page_title=TITLE,
            mode=mode,
            template_name="CPU",
            wikitext=text,
            content_hash=drafts.content_hash(text),
            base_revision_id=None if mode == "new" else 10,
            policy_version="2026-10-24.1",
            schema_version="2026-10-24.1",
            validation={"ok": True},
            refs={},
        )
    )
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO work_items(item_id,product_key,state,detail_json,created_at,updated_at,"
            "owner,draft_id,run_id,workflow) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("work_1", key, state, "{}", 1, 1, OWNER, draft["draft_id"], "run_1", workflow),
        )
        conn.execute(
            "INSERT INTO draft_products VALUES (?,?,?,?)", (draft["draft_id"], OWNER, key, "h")
        )
        conn.execute(
            "INSERT INTO draft_completions VALUES (?,?,?,?)", (draft["draft_id"], OWNER, "{}", 1)
        )
        if ledger:
            conn.execute(
                "INSERT INTO document_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ("sub1", OWNER, "a", "w", key, TITLE, "hash", ledger, "u", 1, "{}"),
            )
    return draft


def only_item():
    return reconcile.report(read=reader(page()))["items"][0]


def rows(table, column, value):
    with store.connect() as conn:
        return conn.execute(f"SELECT * FROM {table} WHERE {column}=?", (value,)).fetchall()


def recovery_history(item_id):
    return [
        {**dict(row), "previous": json.loads(row["previous_json"])}
        for row in rows("work_item_recoveries", "item_id", item_id)
    ]


def add(table, values):
    marks = ",".join("?" * len(values))
    with store.connect() as conn:
        conn.execute(f"INSERT INTO {table} VALUES ({marks})", values)


def test_item_published_through_another_path_is_found():
    seed()
    row = only_item()
    assert row["classification"] == "published_elsewhere"
    assert row["ledger_revision"] == 30
    assert row["stale_reasons"] == ["policy_or_schema_changed", "page_now_exists"]


def test_report_writes_nothing():
    draft = seed()
    assert reconcile.report(read=reader(page()))["writes"] == "none"
    assert rows("drafts", "draft_id", draft["draft_id"])
    assert not rows("work_item_recoveries", "item_id", "work_1")


def test_identical_text_without_a_ledger_row_is_not_publication_evidence():
    draft = seed(ledger=None)
    same = PageSnapshot(TITLE, True, 50, None, draft["wikitext"], "", 7, 0)
    row = reconcile.report(read=reader(same))["items"][0]
    assert row["classification"] == "needs_review"
    assert "no_publication_ledger" in row["blockers"]
    assert reconcile.apply(operator="op", reason="r", read=reader(same))["retired"] == []


def test_open_item_with_no_page_stays_open():
    seed(ledger=None)
    row = reconcile.report(read=reader(page(exists=False)))["items"][0]
    assert row["classification"] == "open"


def test_unread_wiki_is_not_checked_and_retires_nothing():
    seed()
    broken = reader(WikiUnavailableError("down"))
    assert reconcile.report(read=broken)["items"][0]["classification"] == "not_checked"
    assert reconcile.apply(operator="op", reason="r", read=broken)["retired"] == []
    assert rows("work_items", "item_id", "work_1")


def test_apply_retires_and_keeps_a_restorable_copy():
    draft = seed()
    result = reconcile.apply(operator="op", reason="published", read=reader(page()))
    assert result == {"retired": ["work_1"], "skipped": []}
    assert not rows("work_items", "item_id", "work_1")
    for table in ("drafts", "draft_products", "draft_completions", "draft_fingerprints"):
        assert not rows(table, "draft_id", draft["draft_id"])
    history = recovery_history("work_1")[0]
    assert history["to_state"] == reconcile.RETIRED_STATE
    assert history["previous"]["draft"]["wikitext"] == draft["wikitext"]
    assert history["previous"]["work_item"]["product_key"] == KEY
    assert history["previous"]["draft_products"][0]["product_id"] == KEY


def test_apply_twice_changes_nothing_more():
    seed()
    reconcile.apply(operator="op", reason="r", read=reader(page()))
    second = reconcile.apply(operator="op", reason="r", read=reader(page()))
    assert second == {"retired": [], "skipped": []}
    assert len(recovery_history("work_1")) == 1


def test_retired_product_can_be_queued_again():
    seed()
    reconcile.apply(operator="op", reason="r", read=reader(page()))
    assert queue.enqueue(KEY, owner=OWNER)["state"] == "discovered"


def test_product_data_outlives_retirement():
    seed()
    with store.connect() as conn:
        dataset._initialize(conn)
    add(
        "photo_backfill",
        (
            OWNER,
            KEY,
            "snap",
            "pending",
            "representative_photo_unavailable",
            "{}",
            1,
            1,
        ),
    )
    reconcile.apply(operator="op", reason="r", read=reader(page()))
    assert rows("photo_backfill", "product_id", KEY)
    assert rows("document_publications", "product_id", KEY)


@pytest.mark.parametrize(
    "options",
    [
        {"state": "published"},
        {"state": "blocked"},
        {"mode": "edit"},
        {"workflow": "seed"},
    ],
)
def test_apply_only_touches_eligible_items(options):
    seed(**options)
    assert reconcile.apply(operator="op", reason="r", read=reader(page()))["retired"] == []
    assert rows("work_items", "item_id", "work_1")


def test_live_lease_blocks_retirement():
    seed()
    with store.connect() as conn:
        conn.execute("UPDATE work_items SET lease_expires_at=?", (time.time() + 60,))
    assert reconcile.apply(operator="op", reason="r", read=reader(page()))["retired"] == []


def test_page_older_than_the_ledger_blocks_retirement():
    seed(ledger=60)
    assert "page_older_than_ledger" in only_item()["blockers"]


def test_approval_history_blocks_retirement_and_stays_unchanged():
    draft = seed()
    add(
        "draft_approvals",
        ("ap1", draft["draft_id"], OWNER, "a", "b", "{}", "web", "pending", 1, 2, None, None),
    )
    assert reconcile.apply(operator="op", reason="r", read=reader(page()))["retired"] == []
    approval = rows("draft_approvals", "draft_id", draft["draft_id"])
    assert [row["status"] for row in approval] == ["pending"]
    assert rows("drafts", "draft_id", draft["draft_id"])


def test_condition_changed_after_report_is_rechecked_under_the_lock(monkeypatch):
    draft = seed()
    original = reconcile.report

    def report_then_approve(**kwargs):
        result = original(**kwargs)
        add(
            "draft_approvals",
            ("ap1", draft["draft_id"], OWNER, "a", "b", "{}", "web", "pending", 1, 2, None, None),
        )
        return result

    monkeypatch.setattr(reconcile, "report", report_then_approve)
    result = reconcile.apply(operator="op", reason="r", read=reader(page()))
    assert result["retired"] == []
    assert result["skipped"][0]["blockers"] == ["history:draft_approvals.draft_id"]


def test_own_publication_is_ledger_published():
    draft = seed(ledger=None, state="published")
    add("publications", ("pub1", draft["draft_id"], OWNER, TITLE, "h", 44, "web", 1))
    assert only_item()["classification"] == "ledger_published"


def test_settled_item_without_its_draft_finds_the_page_through_the_ledger():
    draft = seed(ledger=None, state="published")
    add("publications", ("pub1", draft["draft_id"], OWNER, TITLE, "h", 44, "web", 1))
    with store.connect() as conn:
        conn.execute("DELETE FROM drafts")
    asked = []

    def read(title):
        asked.append(title)
        return page()

    row = reconcile.report(read=read)["items"][0]
    assert asked == [TITLE]
    assert row["classification"] == "ledger_published"


def test_unlinked_draft_is_reported_and_never_deleted():
    draft = seed()
    with store.connect() as conn:
        conn.execute("DELETE FROM work_items")
    result = reconcile.report(read=reader(page()))
    assert result["unlinked_drafts"][0]["classification"] == "needs_review"
    reconcile.apply(operator="op", reason="r", read=reader(page()))
    assert rows("drafts", "draft_id", draft["draft_id"])


def test_apply_requires_operator_and_reason():
    with pytest.raises(ValueError):
        reconcile.apply(operator=" ", reason="r", read=reader(page()))


def test_new_draft_cannot_publish_over_a_page_that_now_exists():
    draft = dict(
        mode="new",
        base_revision_id=None,
        policy_version=EDITORIAL_POLICY_VERSION,
        schema_version=PRODUCT_SCHEMA_VERSION,
    )
    assert drafts._stale_reason(draft, page()) == "page_now_exists"


def test_stale_reasons_are_all_returned_but_the_first_still_gates():
    draft = dict(mode="edit", base_revision_id=10, policy_version="old", schema_version="old")
    assert drafts.stale_reasons(draft, page()) == [
        "policy_or_schema_changed",
        "page_changed_since_draft",
    ]
    assert drafts._stale_reason(draft, page()) == "policy_or_schema_changed"


def test_cli_report_and_apply(monkeypatch, capsys):
    seed()
    monkeypatch.setattr(reconcile, "get_page_snapshot", reader(page()))
    work_reconcile.main(["report"])
    assert json.loads(capsys.readouterr().out)["counts"] == {"published_elsewhere": 1}
    work_reconcile.main(["apply", "--operator", "op", "--reason", "r"])
    assert json.loads(capsys.readouterr().out)["retired"] == ["work_1"]
