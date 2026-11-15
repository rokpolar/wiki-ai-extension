"""Regression coverage for account-scoped SFX photo job enumeration."""

import json

import app.images.acquisition as photo_acquisition
import app.images.backfill_view as photo_backfill_view
import app.images.candidates_store as candidate_store
import app.images.jobs as photo_jobs
import app.images.views as photo_views
from app.dataset import dataset
from app.integrations.mediawiki.revisions import PageSnapshot
from app.storage.db import connect
from tests.support.draft_publication import PRINCIPAL
from tests.support.photo_dependencies import patch_photo_dependency


def test_image_jobs_are_visible_without_dataset_snapshot():
    with connect() as conn:
        dataset._initialize(conn)
        photo_jobs.ensure(conn)
        for number in range(72):
            photo_jobs.insert_job_row(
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
        photo_jobs.insert_job_row(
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
    result = photo_backfill_view.list_missing_photo_tasks("alice", "account-a", "wiki-a", limit=50)
    assert result["total"] == 72
    assert result["source_counts"] == {"image_jobs": 72, "legacy_photo_backfill": 0}
    assert len(result["items"]) == 50
    assert all(item["page_title"].startswith("SFX") for item in result["items"])
    assert all(item["search"]["progress"] == "not_started" for item in result["items"])
    next_page = photo_backfill_view.list_missing_photo_tasks(
        "alice", "account-a", "wiki-a", limit=50, offset=50
    )
    assert len(next_page["items"]) == 22
    assert {item["job_id"] for item in result["items"]}.isdisjoint(
        {item["job_id"] for item in next_page["items"]}
    )
    assert len(result["items"]) + len(next_page["items"]) == 72


def test_old_backfill_remains_migration_review_and_job_prevents_duplicate():
    with connect() as conn:
        dataset._initialize(conn)
        photo_jobs.ensure(conn)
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
        photo_jobs.insert_job_row(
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
    result = photo_backfill_view.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    assert result["total"] == 2
    legacy = next(x for x in result["items"] if x["source"] == "legacy_photo_backfill")
    assert legacy["product_id"] == "psu:old"
    assert legacy["migration_review"] is True
    assert legacy["job_id"] is None


def test_legacy_projection_bound_to_other_wiki_is_hidden():
    with connect() as conn:
        dataset._initialize(conn)
        photo_jobs.ensure(conn)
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
    result = photo_backfill_view.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    assert result["total"] == 0


def test_partial_search_is_distinct_from_unperformed_search():
    assert photo_views.search_progress(photo_views.empty_stages(), False) == "not_started"
    stages = photo_views.empty_stages()
    stages["official_page"]["performed"] = True
    stages["official_page"]["queries"].append({"url": "https://maker.example/sp750", "at": 1})
    assert photo_views.search_progress(stages, False) == "partial"
    assert photo_views.search_progress(stages, True) == "complete"
    view = photo_views.search_view(stages, False)
    assert view["executed_urls"] == ["https://maker.example/sp750"]
    assert "wiki_file" in view["pending_stages"]
    assert "official_page" not in view["pending_stages"]
    assert view["limited"] is False
    assert (
        photo_acquisition._failure_for("needs_review", "needs_review", "", "", False, None, stages)
        == ""
    )
    assert (
        photo_acquisition._failure_for(
            "needs_review", "needs_review", "", "", False, None, photo_views.empty_stages()
        )
        == "search_not_performed"
    )


def test_queue_read_does_not_create_jobs_or_review_rows():
    with connect() as conn:
        dataset._initialize(conn)
        photo_jobs.ensure(conn)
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
    photo_backfill_view.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    with connect() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM image_jobs").fetchone()[0]
        reviews = conn.execute("SELECT COUNT(*) FROM photo_identity_review").fetchone()[0]
    assert jobs == 0
    assert reviews == 0


def test_reflected_photo_is_not_listed_as_unfinished():
    with connect() as conn:
        dataset._initialize(conn)
        photo_jobs.ensure(conn)
        job_id = photo_jobs.insert_job_row(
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
    result = photo_backfill_view.list_missing_photo_tasks("alice", "account-a", "wiki-a")
    assert result["total"] == 0
    assert result["source_counts"]["image_jobs"] == 0


def test_legacy_candidate_review_is_idempotent_and_does_not_assign_a_wiki():
    with connect() as conn:
        dataset._initialize(conn)
        photo_jobs.ensure(conn)
        job_id = photo_jobs.insert_job_row(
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
        candidate_store.save_image_candidate(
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
    candidate_store.save_image_candidate(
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
    candidate_store.save_image_candidate(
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
    candidate_store.save_image_candidate(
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
    candidate_store.save_image_candidate(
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
    first = photo_backfill_view.review_legacy_image_candidates("alice", "account-a", "wiki-a")
    second = photo_backfill_view.review_legacy_image_candidates("alice", "account-a", "wiki-a")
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
        photo_jobs.ensure(conn)
        job_id = photo_jobs.insert_job_row(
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
    job = photo_acquisition.acquire(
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


def test_completed_job_must_suppress_its_pending_legacy_projection():
    with connect() as c:
        dataset._initialize(c)
        photo_jobs.ensure(c)
        jid = photo_jobs.insert_job_row(
            c,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="page:7",
            product_id="psu:x",
            title="Done",
            page_id=7,
            review=0,
            created_at=1.0,
        )
        c.execute(
            "update image_jobs set reflect_status='verified',wiki_filename='Done.png' where job_id=?",
            (jid,),
        )
        c.execute(
            "insert into photo_backfill values (?,?,?,?,?,?,?,?)",
            (
                "alice",
                "psu:x",
                "s",
                "pending",
                "old",
                json.dumps({"account_id": "a", "wiki_id": "w", "page_id": 7, "page_title": "Done"}),
                1.0,
                1.0,
            ),
        )
    result = photo_backfill_view.list_missing_photo_tasks("alice", "a", "w")
    assert result["total"] == 0, result


def test_queue_read_must_not_create_schema():
    with connect() as c:
        before = list(c.execute("select name from sqlite_master where type='table'"))
    photo_backfill_view.list_missing_photo_tasks("alice", "a", "w")
    with connect() as c:
        after = list(c.execute("select name from sqlite_master where type='table'"))
    assert before == after, "read created tables: " + str(
        set(map(tuple, after)) - set(map(tuple, before))
    )


def test_queue_must_not_expose_foreign_candidate_inside_owned_job():
    candidate_store.save_image_candidate(
        {
            "owner": "alice",
            "product_id": "psu:maker:device",
            "account_id": "foreign-account",
            "wiki_id": "foreign-wiki",
            "source_page_url": "https://foreign.example/private-source",
            "image_url": "https://foreign.example/private-photo.png",
            "match_evidence": "device",
            "rights_holder": "Someone",
            "reuse_basis": "unknown",
            "review_status": "pending_review",
            "status": "rights_review_required",
            "rights_status": "needs_review",
            "sha256": "f" * 64,
        }
    )
    snapshot = PageSnapshot("Maker Device", False, None, None, "", "u", None, 0)
    photo_acquisition.open_for_document(
        PRINCIPAL,
        snapshot,
        {
            "category": "psu",
            "manufacturer": "Maker",
            "model": "Device",
            "product_id": "psu:maker:device",
        },
    )
    result = photo_backfill_view.list_missing_photo_tasks(
        "alice", PRINCIPAL.account_id, PRINCIPAL.wiki_id
    )
    assert "foreign.example" not in json.dumps(result), result


def test_link_report_must_refresh_previously_unbound_candidate():
    with connect() as c:
        photo_jobs.ensure(c)
        jid = photo_jobs.insert_job_row(
            c,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="page:7",
            product_id="psu:maker:device",
            title="Maker Device",
            page_id=7,
            review=0,
            created_at=1.0,
        )
        c.execute(
            "update image_jobs set selected_json=? where job_id=?",
            (
                json.dumps(
                    {
                        "identity": {"model": "Device"},
                        "candidates": [
                            {
                                "candidate_id": "old",
                                "sha256": "a" * 64,
                                "migration_review": True,
                                "wiki_scoped": False,
                                "rights_status": "needs_review",
                            }
                        ],
                    }
                ),
                jid,
            ),
        )
    candidate_store.save_image_candidate(
        {
            "candidate_id": "old",
            "owner": "alice",
            "product_id": "psu:maker:device",
            "account_id": "a",
            "wiki_id": "w",
            "source_page_url": "https://source.example/device",
            "image_url": "https://cdn.example/photo.png",
            "match_evidence": "Device",
            "rights_holder": "Photographer",
            "reuse_basis": "CC BY 4.0",
            "reuse_basis_type": "creative_commons",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "review_status": "reviewed",
            "status": "validated",
            "rights_status": "verified",
            "match_status": "verified",
            "sha256": "a" * 64,
        }
    )
    result = photo_backfill_view.review_legacy_image_candidates("alice", "a", "w")
    assert result["linked"] == 1
    attached = photo_views.public_job(jid)["candidates"][0]
    assert attached["wiki_scoped"] is True and attached["rights_status"] == "verified", attached

    with connect() as conn:
        before = tuple(
            conn.execute(
                "SELECT selected_json,updated_at FROM image_jobs WHERE job_id=?", (jid,)
            ).fetchone()
        )
    assert photo_backfill_view.review_legacy_image_candidates("alice", "a", "w") == result
    with connect() as conn:
        after = tuple(
            conn.execute(
                "SELECT selected_json,updated_at FROM image_jobs WHERE job_id=?", (jid,)
            ).fetchone()
        )
    assert before == after


def test_queue_read_does_not_initialize_a_missing_database(monkeypatch, tmp_path):
    from app.core.config import settings

    path = tmp_path / "missing-directory" / "plugin.sqlite3"
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(path))
    assert photo_backfill_view.list_missing_photo_tasks("alice", "a", "w")["total"] == 0
    assert dataset.photo_backfill("alice") == []
    assert not path.parent.exists()


def test_read_filters_foreign_snapshots_already_stored_in_job():
    candidate = candidate_store.save_image_candidate(
        {
            "owner": "alice",
            "product_id": "psu:maker:device",
            "account_id": "other",
            "wiki_id": "other",
            "source_page_url": "https://foreign.example/source",
            "image_url": "https://foreign.example/photo",
            "match_evidence": "device",
            "rights_holder": "Someone",
            "reuse_basis": "unknown",
            "review_status": "pending_review",
            "status": "rights_review_required",
            "rights_status": "needs_review",
            "sha256": "f" * 64,
        }
    )
    snapshot = PageSnapshot("Maker Device", False, None, None, "", "u", None, 0)
    jid = photo_acquisition.open_for_document(
        PRINCIPAL, snapshot, {"category": "psu", "manufacturer": "Maker", "model": "Device"}
    )
    stale = {
        "candidate_id": candidate["candidate_id"],
        "image_url": candidate["image_url"],
        "wiki_scoped": True,
    }
    with connect() as conn:
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (json.dumps({"candidates": [stale], "selected": stale}), jid),
        )
        before = conn.execute(
            "SELECT selected_json FROM image_jobs WHERE job_id=?", (jid,)
        ).fetchone()[0]
    result = photo_backfill_view.list_missing_photo_tasks(
        "alice", PRINCIPAL.account_id, PRINCIPAL.wiki_id
    )
    assert result["items"][0]["candidates"] == []
    assert result["items"][0]["selected"] is None
    with connect() as conn:
        assert (
            conn.execute("SELECT selected_json FROM image_jobs WHERE job_id=?", (jid,)).fetchone()[
                0
            ]
            == before
        )


def test_completed_product_does_not_hide_a_different_document():
    with connect() as conn:
        dataset._initialize(conn)
        jid = photo_jobs.insert_job_row(
            conn,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="page:7",
            product_id="psu:x",
            title="Done",
            page_id=7,
            review=0,
            created_at=1.0,
        )
        conn.execute("UPDATE image_jobs SET reflect_status='verified' WHERE job_id=?", (jid,))
        conn.execute(
            "INSERT INTO photo_backfill VALUES (?,?,?,?,?,?,?,?)",
            (
                "alice",
                "psu:x",
                "s",
                "pending",
                "old",
                json.dumps(
                    {
                        "account_id": "a",
                        "wiki_id": "w",
                        "page_id": 8,
                        "page_title": "Another document",
                    }
                ),
                1.0,
                1.0,
            ),
        )
    result = photo_backfill_view.list_missing_photo_tasks("alice", "a", "w")
    assert result["total"] == 1
    assert result["items"][0]["page_title"] == "Another document"


def test_read_connection_enforces_query_only_and_does_not_initialize(monkeypatch):
    import sqlite3

    import pytest

    with connect() as conn:
        dataset._initialize(conn)

    def initialize_would_write(*args, **kwargs):
        raise AssertionError("a queue read attempted initialization")

    monkeypatch.setattr(dataset, "_initialize", initialize_would_write)
    patch_photo_dependency(monkeypatch, "ensure", initialize_would_write)
    from app.storage.db import query_only_connection

    with query_only_connection() as conn:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("CREATE TABLE forbidden_write (id INTEGER)")
    assert photo_backfill_view.list_missing_photo_tasks("alice", "a", "w")["total"] == 0
    assert dataset.photo_backfill("alice") == []


def test_newer_observed_absence_is_not_hidden_by_old_completion():
    with connect() as conn:
        dataset._initialize(conn)
        jid = photo_jobs.insert_job_row(
            conn,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="page:7",
            product_id="psu:x",
            title="Done",
            page_id=7,
            review=0,
            created_at=1.0,
        )
        conn.execute(
            "UPDATE image_jobs SET reflect_status='verified',result_revision_id=8 WHERE job_id=?",
            (jid,),
        )
        detail = {
            "account_id": "a",
            "wiki_id": "w",
            "page_id": 7,
            "page_title": "Done",
            "checked_revision_id": 9,
            "absence_verified": True,
        }
        conn.execute(
            "INSERT INTO photo_backfill VALUES (?,?,?,?,?,?,?,?)",
            ("alice", "psu:x", "s", "pending", "photo_removed", json.dumps(detail), 1.0, 2.0),
        )
    result = photo_backfill_view.list_missing_photo_tasks("alice", "a", "w")
    assert result["total"] == 1
    assert result["items"][0]["reason"] == "photo_removed"
