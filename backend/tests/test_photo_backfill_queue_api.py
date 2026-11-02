"""Regression coverage for account-scoped SFX photo job enumeration."""

import json

from app.collection import dataset
from app.plugin import photo_acquisition as photos
from app.storage.pipeline import connect


def test_image_jobs_are_visible_without_dataset_snapshot():
    with connect() as conn:
        dataset._initialize(conn)
        photos.ensure(conn)
        for number in range(72):
            photos._insert_job(
                conn,
                account_id="account-a",
                wiki_id="wiki-a",
                owner="alice",
                key=f"title:sfx-{number}",
                product_id="",
                title=f"SFX {number}",
                page_id=None,
                review=0,
                created_at=float(number + 1),
            )
        photos._insert_job(
            conn,
            account_id="account-b",
            wiki_id="wiki-b",
            owner="alice",
            key="title:private",
            product_id="",
            title="Other account",
            page_id=None,
            review=0,
            created_at=73.0,
        )
    result = photos.list_missing_photo_tasks("alice", "account-a", "wiki-a", limit=50)
    assert result["total"] == 72
    assert result["source_counts"] == {"image_jobs": 72, "legacy_photo_backfill": 0}
    assert len(result["items"]) == 50
    assert all(item["page_title"].startswith("SFX") for item in result["items"])
    assert all(
        item["search"]["progress"] == "not_started" for item in result["items"]
    )
    next_page = photos.list_missing_photo_tasks(
        "alice", "account-a", "wiki-a", limit=50, offset=50
    )
    assert len(next_page["items"]) == 22
    assert {item["job_id"] for item in result["items"]}.isdisjoint(
        {item["job_id"] for item in next_page["items"]}
    )


def test_old_backfill_remains_migration_review_and_job_prevents_duplicate():
    with connect() as conn:
        dataset._initialize(conn)
        photos.ensure(conn)
        conn.execute(
            """INSERT INTO photo_backfill
               (owner, product_id, snapshot_id, status, reason, detail_json, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                "alice",
                "psu:old",
                "snapshot-1",
                "pending",
                "rights_unverified",
                json.dumps({}),
                1.0,
                1.0,
            ),
        )
        conn.execute(
            """INSERT INTO photo_backfill
               (owner, product_id, snapshot_id, status, reason, detail_json, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                "alice",
                "psu:current",
                "snapshot-2",
                "pending",
                "rights_unverified",
                json.dumps({}),
                2.0,
                2.0,
            ),
        )
        photos._insert_job(
            conn,
            account_id="account-a",
            wiki_id="wiki-a",
            owner="alice",
            key="title:current",
            product_id="psu:current",
            title="Current PSU",
            page_id=None,
            review=0,
            created_at=3.0,
        )
    result = photos.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    assert result["total"] == 2
    legacy = next(
        x for x in result["items"] if x["source"] == "legacy_photo_backfill"
    )
    assert legacy["product_id"] == "psu:old"
    assert legacy["migration_review"] is True
    assert legacy["job_id"] is None


def test_legacy_projection_bound_to_other_wiki_is_hidden():
    with connect() as conn:
        dataset._initialize(conn)
        photos.ensure(conn)
        conn.execute(
            """INSERT INTO photo_backfill
               (owner, product_id, snapshot_id, status, reason, detail_json, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                "alice",
                "psu:foreign",
                "snapshot-3",
                "pending",
                "rights_unverified",
                json.dumps({"account_id": "account-b", "wiki_id": "wiki-b"}),
                1.0,
                1.0,
            ),
        )
    result = photos.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    assert result["total"] == 0


def test_partial_search_is_distinct_from_unperformed_search():
    assert photos._search_progress(photos.empty_stages(), False) == "not_started"
    stages = photos.empty_stages()
    stages["official_page"]["performed"] = True
    assert photos._search_progress(stages, False) == "partial"
    assert photos._search_progress(stages, True) == "complete"
