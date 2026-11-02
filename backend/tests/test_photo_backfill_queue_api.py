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
    assert all(item["search"]["progress"] == "not_started" for item in result["items"])
    next_page = photos.list_missing_photo_tasks("alice", "account-a", "wiki-a", limit=50, offset=50)
    assert len(next_page["items"]) == 22
    assert {item["job_id"] for item in result["items"]}.isdisjoint(
        {item["job_id"] for item in next_page["items"]}
    )
    assert len(result["items"]) + len(next_page["items"]) == 72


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
    legacy = next(x for x in result["items"] if x["source"] == "legacy_photo_backfill")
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
    stages["official_page"]["queries"].append({"url": "https://maker.example/sp750", "at": 1})
    assert photos._search_progress(stages, False) == "partial"
    assert photos._search_progress(stages, True) == "complete"
    view = photos._search_view(stages, False)
    assert view["executed_urls"] == ["https://maker.example/sp750"]
    assert "wiki_file" in view["pending_stages"]
    assert "official_page" not in view["pending_stages"]
    assert view["limited"] is False
    assert photos._failure_for("needs_review", "needs_review", "", "", False, None, stages) == ""
    assert (
        photos._failure_for(
            "needs_review", "needs_review", "", "", False, None, photos.empty_stages()
        )
        == "search_not_performed"
    )


def test_queue_read_does_not_create_jobs_or_review_rows():
    with connect() as conn:
        dataset._initialize(conn)
        photos.ensure(conn)
        conn.execute(
            """INSERT INTO photo_backfill
               (owner, product_id, snapshot_id, status, reason, detail_json, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                "alice",
                "psu:legacy",
                "snapshot-read",
                "pending",
                "rights_unverified",
                json.dumps(
                    {"account_id": "account-a", "wiki_id": "wiki-a", "page_title": "Legacy"}
                ),
                1.0,
                1.0,
            ),
        )
    photos.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    with connect() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM image_jobs").fetchone()[0]
        reviews = conn.execute("SELECT COUNT(*) FROM photo_identity_review").fetchone()[0]
    assert jobs == 0
    assert reviews == 0


def test_reflected_photo_is_not_listed_as_unfinished():
    with connect() as conn:
        dataset._initialize(conn)
        photos.ensure(conn)
        job_id = photos._insert_job(
            conn,
            account_id="account-a",
            wiki_id="wiki-a",
            owner="alice",
            key="title:done",
            product_id="psu:done",
            title="Done PSU",
            page_id=None,
            review=0,
            created_at=1.0,
        )
        conn.execute(
            "UPDATE image_jobs SET reflect_status='verified', wiki_filename='Done.png' WHERE job_id=?",
            (job_id,),
        )
    result = photos.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    assert result["total"] == 0
    assert result["source_counts"]["image_jobs"] == 0


def test_legacy_candidate_review_is_idempotent_and_does_not_assign_a_wiki():
    from app.plugin import store

    with connect() as conn:
        dataset._initialize(conn)
        photos.ensure(conn)
        job_id = photos._insert_job(
            conn,
            account_id="account-a",
            wiki_id="wiki-a",
            owner="alice",
            key="title:sp750",
            product_id="psu:lianli:sp750",
            title="LIAN LI SP750",
            page_id=None,
            review=0,
            created_at=1.0,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (
                json.dumps(
                    {
                        "candidates": [],
                        "identity": {"model": "SP750", "hardware_revision": "rev A"},
                    }
                ),
                job_id,
            ),
        )
    for number in range(46):
        store.save_image_candidate(
            {
                "owner": "alice",
                "product_id": f"psu:legacy:{number}",
                "source_page_url": "https://maker.example/old",
                "image_url": f"https://cdn.example/{number}.png",
                "match_evidence": "stored",
                "rights_holder": "Unknown",
                "reuse_basis": "unconfirmed",
                "review_status": "pending_review",
                "status": "rights_review_required",
                "rights_status": "needs_review",
                "sha256": f"{number:064x}"[-64:],
            }
        )
    store.save_image_candidate(
        {
            "owner": "alice",
            "product_id": "psu:lianli:sp750",
            "source_page_url": "https://maker.example/sp750",
            "image_url": "https://cdn.example/sp750.png",
            "match_evidence": "SP750 rev A",
            "rights_holder": "TK Lab",
            "reuse_basis": "CC BY 4.0",
            "reuse_basis_type": "creative_commons",
            "license_name": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "review_status": "pending_review",
            "status": "validated",
            "rights_status": "verified",
            "match_status": "verified",
            "account_id": "account-a",
            "wiki_id": "wiki-a",
            "sha256": "a" * 64,
        }
    )
    store.save_image_candidate(
        {
            "owner": "alice",
            "product_id": "psu:lianli:sp750",
            "source_page_url": "https://maker.example/other-rev",
            "image_url": "https://cdn.example/revb.png",
            "match_evidence": "SP750 rev B",
            "rights_holder": "TK Lab",
            "reuse_basis": "CC BY 4.0",
            "reuse_basis_type": "creative_commons",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "review_status": "pending_review",
            "status": "validated",
            "rights_status": "verified",
            "match_status": "verified",
            "account_id": "account-a",
            "wiki_id": "wiki-a",
            "sha256": "b" * 64,
        }
    )
    store.save_image_candidate(
        {
            "owner": "alice",
            "product_id": "psu:lianli:sp750",
            "source_page_url": "https://maker.example/pending",
            "image_url": "https://cdn.example/pending.png",
            "match_evidence": "SP750 rev A",
            "rights_holder": "TK Lab",
            "reuse_basis": "unconfirmed",
            "review_status": "pending_review",
            "status": "rights_review_required",
            "rights_status": "needs_review",
            "match_status": "needs_review",
            "account_id": "account-a",
            "wiki_id": "wiki-a",
            "sha256": "c" * 64,
        }
    )
    store.save_image_candidate(
        {
            "owner": "alice",
            "product_id": "psu:lianli:sp750",
            "source_page_url": "https://maker.example/foreign",
            "image_url": "https://cdn.example/foreign.png",
            "match_evidence": "SP750 rev A",
            "rights_holder": "TK Lab",
            "reuse_basis": "CC BY 4.0",
            "reuse_basis_type": "creative_commons",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "review_status": "pending_review",
            "status": "validated",
            "rights_status": "verified",
            "match_status": "verified",
            "account_id": "account-b",
            "wiki_id": "wiki-b",
            "sha256": "d" * 64,
        }
    )
    first = photos.review_legacy_image_candidates("alice", "account-a", "wiki-a")
    second = photos.review_legacy_image_candidates("alice", "account-a", "wiki-a")
    assert first == second
    assert first["migration_review"] == 46
    assert first["linked"] == 1
    assert first["rejected"] == 2
    assert first["unresolved"] == 1
    assert first["total"] == 50
    with connect() as conn:
        unbound = conn.execute(
            "SELECT COUNT(*) FROM image_candidates WHERE owner='alice' AND account_id=''"
        ).fetchone()[0]
        attached = json.loads(
            conn.execute("SELECT selected_json FROM image_jobs WHERE owner='alice'").fetchone()[0]
        )["candidates"]
        still_review = conn.execute(
            "SELECT rights_status FROM image_candidates WHERE sha256=?",
            ("c" * 64,),
        ).fetchone()[0]
    assert unbound == 46
    assert len(attached) == 1
    assert attached[0]["sha256"] == "a" * 64
    assert attached[0]["rights_status"] == "verified"
    assert still_review == "needs_review"


def test_fetched_official_page_is_partial_until_every_stage_finishes():
    with connect() as conn:
        photos.ensure(conn)
        job_id = photos._insert_job(
            conn,
            account_id="account-a",
            wiki_id="wiki-a",
            owner="alice",
            key="title:sp750",
            product_id="psu:lianli:sp750",
            title="LIAN LI SP750",
            page_id=None,
            review=0,
            created_at=1.0,
        )
    job = photos.acquire(
        job_id,
        [{"url": "https://maker.example/sp750", "kind": "official_page"}],
        fetcher=lambda url: {
            "url": url,
            "status": 200,
            "text": "<article><p>LIAN LI SP750</p></article>",
        },
        identity={"manufacturer": "LIAN LI", "model": "SP750"},
        upload=False,
    )
    assert job["search"]["progress"] == "partial"
    assert job["failure_reason"] != "search_not_performed"
    assert job["search"]["executed_urls"] == ["https://maker.example/sp750"]
    assert "commons_external" in job["search"]["pending_stages"]
