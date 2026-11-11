import json
import sqlite3

import pytest

import app.images.acquisition as photo_acquisition
import app.images.backfill_view as photo_backfill_view
import app.images.views as photo_views
from app.cli.image_candidates_migrate import backup_database
from app.core.config import settings
from app.core.principal import DraftPrincipal
from app.images.runtime import (
    ACTIVE_LEASE,
    assert_active_lease,
    begin,
    finish,
    retry_policy,
    run_history,
    state_view,
)
from app.storage.pipeline import connect
from tests.images.test_photo_quality_pipeline import job

P = DraftPrincipal("alice", "w", 1, "a")


def test_retry_backoff_limit_and_hold_policies():
    one = retry_policy("download_failed", 1, now=100)
    two = retry_policy("download_failed", 2, now=100)
    assert two["next_retry_at"] - 100 == 2 * (one["next_retry_at"] - 100)
    assert not retry_policy("download_failed", settings.PHOTO_MAX_ATTEMPTS)["retryable"]
    for error in ["http_not_found", "model_mismatch", "rights_unverified", "placeholder_image"]:
        assert retry_policy(error, 1)["next_retry_at"] is None
    assert retry_policy("upload_outcome_unknown", 1)["action"] == "recover_wiki_file_first"


def test_leases_prevent_duplicates_and_fence_stale_workers(monkeypatch):
    jid = job()
    run, token = begin(jid)
    with pytest.raises(ValueError, match="already_running"):
        begin(jid)
    context = ACTIVE_LEASE.set((jid, token))
    assert_active_lease()
    with connect() as conn:
        conn.execute(
            "UPDATE image_jobs SET lock_json=? WHERE job_id=?", (json.dumps({"until": 1}), jid)
        )
    with pytest.raises(ValueError, match="lease_lost"):
        assert_active_lease()
    ACTIVE_LEASE.reset(context)
    later, later_token = begin(jid)
    with pytest.raises(ValueError, match="lease_lost"):
        finish(jid, run, token)
    finish(jid, later, later_token)
    assert [r["outcome"] for r in run_history(P, jid)] == ["interrupted", "finished"]
    assert not run_history(DraftPrincipal("bob", "w", 2, "b"), jid)


def test_bounded_acquisition_counts_attempts_and_preserves_partial_reason(monkeypatch):
    jid = job()
    monkeypatch.setattr(settings, "PHOTO_ACQUIRE_MAX_REQUESTS", 1)
    result = photo_acquisition.acquire(
        jid,
        [{"url": "https://maker.example/a"}],
        fetcher=lambda url: {"text": '<img src="/a.png">'},
        identity={"model_number": "U-750"},
    )
    assert result["search"]["limited"]
    assert result["search"]["progress"] == "partial"
    assert result["failure_reason"] != "search_not_performed"
    assert result["attempts"] == 1
    assert run_history(P, jid)[0]["request_count"] == 1


def test_migration_dry_run_is_read_only_and_missing_database_stays_missing(tmp_path, monkeypatch):
    path = tmp_path / "missing.sqlite3"
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(path))
    assert (
        photo_backfill_view.review_legacy_image_candidates("alice", "a", "w", dry_run=True)["total"]
        == 0
    )
    assert not path.exists()


def test_backup_preserves_all_rows_and_never_overwrites(tmp_path):
    jid = job()
    target = tmp_path / "backup.sqlite3"
    result = backup_database(target)
    assert result["sha256"]
    import sqlite3

    with sqlite3.connect(target) as conn:
        assert conn.execute("SELECT job_id FROM image_jobs").fetchone()[0] == jid
    with pytest.raises(FileExistsError):
        backup_database(target)


@pytest.mark.parametrize(
    "fields,status",
    [
        ({"candidates": []}, "search_pending"),
        ({"candidates": [{"file_status": "invalid"}]}, "candidate_invalid"),
        ({"reflect_status": "verified"}, "completed"),
        ({"migration_review": True}, "blocked"),
        ({"upload_status": "uploaded"}, "uploaded"),
    ],
)
def test_processing_state_is_independent_of_search(fields, status):
    assert state_view(fields) == status


def test_network_failure_is_scheduled_but_not_retried_before_due():
    from app.images.runtime import retry_job

    jid = job()

    def fail(url):
        raise ConnectionError("temporary")

    result = photo_acquisition.acquire(
        jid, [{"url": "https://maker.example/a"}], fetcher=fail, identity={}
    )
    assert result["next_retry_at"]
    assert run_history(P, jid)[-1]["error_code"] == "source_unavailable"
    with pytest.raises(ValueError, match="retry_not_due"):
        retry_job(P, jid)


def test_selected_job_keeps_the_scheduled_upload_retry():
    jid = job()
    run, token = begin(jid)
    finish(jid, run, token, {"selected": {"sha256": "a"}, "failure_reason": "upload_failed"})
    assert photo_views.public_job(jid)["next_retry_at"]
    assert run_history(P, jid)[-1]["outcome"] == "failed"
    assert run_history(P, jid)[-1]["error_code"] == "upload_failed"


def _upload_job(intent_sha, recover):
    jid = job()
    chosen = {"match_status": "verified", "rights_status": "verified", "sha256": "new"}
    with connect() as conn:
        conn.execute(
            "UPDATE image_jobs SET selected_json=?, upload_status='failed' WHERE job_id=?",
            (
                json.dumps(
                    {
                        "identity": {},
                        "candidates": [chosen],
                        "selected": chosen,
                        "upload_intent": {"sha256": intent_sha},
                    }
                ),
                jid,
            ),
        )
    uploads = []

    def uploader(selected):
        uploads.append(selected["sha256"])
        return {"filename": "New.png"}

    uploader.recover = recover
    result = photo_acquisition.acquire(
        jid,
        [],
        fetcher=None,
        identity={},
        upload=True,
        uploader=uploader,
        file_lookup=lambda name: {
            "observed_file_status": "verified",
            "filename": name,
            "url": "https://wiki.test/" + name,
            "sha256": "new",
            "transient": False,
        },
    )
    return result, uploads


@pytest.mark.parametrize("intent_sha", ["new", "old"])
def test_absent_interrupted_upload_is_replaced_by_a_new_attempt(intent_sha):
    result, uploads = _upload_job(intent_sha, lambda intent: {"absent": True})
    assert uploads == ["new"]
    assert result["upload_status"] == "uploaded"


def test_unknown_interrupted_upload_is_never_replayed():
    result, uploads = _upload_job("new", lambda intent: None)
    assert not uploads
    assert result["upload_status"] == "failed"


def test_changed_candidate_stays_blocked_until_the_old_upload_is_resolved():
    def revoked(intent):
        raise PermissionError("image_admin_approval_required")

    for recover in (lambda intent: None, revoked):
        result, uploads = _upload_job("old", recover)
        assert not uploads
        assert result["upload_status"] == "blocked"


@pytest.mark.parametrize(
    "failures",
    [
        ["http_not_found", "download_failed"],
        ["download_failed", "http_not_found"],
    ],
)
def test_transient_candidate_failure_keeps_the_job_retryable(failures):
    jid = job()
    run, token = begin(jid)
    candidates = [{"file_validation": {"result": failure}} for failure in failures]
    finish(jid, run, token, {"selected": None, "candidates": candidates})
    assert photo_views.public_job(jid)["next_retry_at"]
    assert run_history(P, jid)[-1]["error_code"] == "download_failed"


def test_permanent_candidate_failures_do_not_schedule_a_retry():
    jid = job()
    run, token = begin(jid)
    candidates = [{"file_validation": {"result": "http_not_found"}}]
    finish(jid, run, token, {"selected": None, "candidates": candidates})
    assert photo_views.public_job(jid)["next_retry_at"] is None


def test_acquisition_releases_the_write_lock_during_network_calls():
    jid = job()
    writable = []

    def probe():
        conn = sqlite3.connect(settings.PLUGIN_DB_PATH, timeout=0)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.rollback()
            writable.append(True)
        except sqlite3.OperationalError:
            writable.append(False)
        finally:
            conn.close()

    def fetch_page(url):
        probe()
        return {"text": '<img src="/a.png"><img src="/b.png"><img src="/c.png">'}

    def fetch_image(url):
        probe()
        return None, {
            "status": "failed",
            "error_code": "source_blocked",
            "file_validation": {"result": "download_failed"},
        }

    photo_acquisition.acquire(
        jid,
        [{"url": "https://maker.example/a"}, {"url": "https://maker.example/b"}],
        fetcher=fetch_page,
        identity={"model_number": "U-750"},
        image_fetcher=fetch_image,
    )
    assert len(writable) >= 5
    assert all(writable)
