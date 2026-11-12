"""Backfill leases, upload interruption, and concurrent Wiki edits."""

import pytest

import app.core.timeutil as photo_timeutil
import app.images.acquisition as photo_acquisition
import app.images.backfill_apply as photo_backfill_apply
import app.images.backfill_manifest as photo_backfill_manifest
import app.images.candidates_store as candidate_store
import app.images.jobs as photo_jobs
import app.images.judgment as photo_judgment
import app.images.upload as photo_upload
import app.images.views as photo_views
import app.storage.pipeline as photo_pipeline
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.storage.pipeline import connect
from tests.support.draft_publication import PRINCIPAL
from tests.support.photo_acquisition import VERIFIED
from tests.support.photo_backfill_defects import TEXT, _item, _manifest, _page
from tests.support.photo_dependencies import patch_photo_dependency
from tests.support.tool_dependencies import patch_tool_dependency


def env(observed=None):
    obs = dict(VERIFIED if observed is None else observed)
    obs["filename"] = ""
    manifest = _manifest(
        [{**_item(7, "Intel Core i5-12400"), "product_id": "cpu:intel:corei512400"}]
    )

    def lookup(name):
        return {
            "observed_file_status": "verified"
            if name in ("Uploaded.png", "Other.png")
            else "missing",
            "filename": name,
            "sha256": VERIFIED["sha256"],
            "url": "https://wiki.test/" + name,
        }

    def writer(title, text, rev):
        return {"revision_id": 4, "wikitext": text, "page_title": title}

    args = dict(
        reader=lambda *a: _page(observed=obs),
        writer=writer,
        file_lookup=lookup,
        renderer=lambda text: text,
        uploader=lambda c: {"filename": "Uploaded.png"},
        batch=1,
    )
    return manifest, args


def test_active_lock_must_block_resume():
    manifest, args = env()
    photo_backfill_apply._remember(
        manifest["manifest_hash"], "page:7", "running", {"lock_until": photo_timeutil.now() + 300}
    )
    uploads = []
    args["uploader"] = lambda c: uploads.append(c) or {"filename": "Uploaded.png"}
    result = photo_backfill_apply.apply_manifest(manifest, **args, resume=True)
    assert result["results"][0]["skipped"] == "locked"
    assert not uploads, "active lock was bypassed: resume uploaded a file"


def test_two_resume_workers_must_not_both_upload():
    import multiprocessing

    ctx = multiprocessing.get_context("fork")
    manifest, args = env()
    # Initialize before forking, but do not preclaim: the two processes share a real SQLite file.
    with photo_pipeline.connect() as conn:
        photo_jobs.ensure(conn)
    entered, release = ctx.Event(), ctx.Event()
    events = ctx.Queue()

    def upload(c):
        events.put(("upload", c["sha256"]))
        entered.set()
        if not release.wait(10):
            raise TimeoutError("test did not release uploader")
        return {"filename": "Uploaded.png"}

    args["uploader"] = upload

    def worker():
        try:
            events.put(
                ("result", photo_backfill_apply.apply_manifest(manifest, **args, resume=True))
            )
        except Exception as e:
            events.put(("error", str(e)))

    first, second = ctx.Process(target=worker), ctx.Process(target=worker)
    first.start()
    try:
        assert entered.wait(10)
        second.start()
        second.join(10)
        assert not second.is_alive()
    finally:
        release.set()
        first.join(10)
        for process in (first, second):
            if process.pid and process.is_alive():
                process.terminate()
                process.join()
    found = [events.get(timeout=2) for _ in range(3)]
    assert len([row for row in found if row[0] == "upload"]) == 1
    results = [row[1] for row in found if row[0] == "result"]
    assert len(results) == 2, found
    assert sum(bool(result["results"][0].get("applied")) for result in results) == 1
    assert any(result["results"][0].get("skipped") == "locked" for result in results)


def test_crash_after_upload_must_leave_durable_intent():
    manifest, args = env()
    receipts = []

    def upload(c):
        receipts.append(c["sha256"])
        raise SystemExit("simulated process death after remote upload")

    args["uploader"] = upload
    with pytest.raises(SystemExit):
        photo_backfill_apply.apply_manifest(manifest, **args)
    prior = photo_backfill_apply._prior_payload(manifest["manifest_hash"], "page:7")
    assert (
        prior and prior.get("sha256") == VERIFIED["sha256"]
    ), f"upload happened, durable checkpoint absent: {prior}"


def test_conflict_must_preserve_new_valid_photo():
    manifest, args = env()
    old = TEXT  # Automatic backfill only edits an empty photo field.
    new = TEXT.replace("}}", "|사진=Other.png}}")
    reads = []
    writes = []

    def reader(*a):
        reads.append(1)
        return _page(
            observed={**VERIFIED, "filename": ""},
            wikitext=old if len(reads) == 1 else new,
            revision_id=3 if len(reads) == 1 else 4,
        )

    def writer(title, text, rev):
        writes.append(text)
        if len(writes) == 1:
            raise WikiApiError("conflict", code="editconflict")
        return {"revision_id": 5, "wikitext": text, "page_title": title}

    args.update(reader=reader, writer=writer)
    photo_backfill_apply.apply_manifest(manifest, **args)
    assert len(writes) == 1, "second write overwrote another editor photo: " + writes[-1]


def test_wrong_uploaded_hash_must_not_complete():
    manifest, args = env()
    lookup = args["file_lookup"]
    args["file_lookup"] = lambda name: {**lookup(name), "sha256": "b" * 64}
    result = photo_backfill_apply.apply_manifest(manifest, **args)
    assert not result["results"][0]["applied"], "different wiki bytes were accepted as complete"


def test_prepare_without_product_id_must_accept_same_normalized_product():
    snapshot = PageSnapshot(
        "Intel Core i5-12400", False, None, None, "", "https://wiki.test/x", None, 0
    )
    jid = photo_acquisition.open_for_document(
        PRINCIPAL, snapshot, {"category": "cpu", "manufacturer": "Intel", "model": "Core i5-12400"}
    )
    photo_jobs.require_image_job(
        jid, PRINCIPAL.username, PRINCIPAL.account_id, PRINCIPAL.wiki_id, "cpu:intel:corei512400"
    )


def test_final_hash_is_rechecked_after_the_article_write():
    manifest, args = env()
    lookup, writer = args["file_lookup"], args["writer"]
    written = []

    def write(*a):
        written.append(True)
        return writer(*a)

    args["writer"] = write
    args["file_lookup"] = lambda name: {
        **lookup(name),
        "sha256": "b" * 64 if written else VERIFIED["sha256"],
    }
    result = photo_backfill_apply.apply_manifest(manifest, **args)
    assert written
    assert not result["results"][0]["applied"]
    assert result["results"][0]["hold_reason"] == "file_hash_mismatch"


def test_interrupted_upload_is_recovered_without_reupload():
    manifest, args = env()
    uploads, recovered = [], []

    def upload(candidate):
        uploads.append(candidate)
        raise SystemExit("uploaded but response lost")

    def recover(intent):
        recovered.append(intent)
        return {"filename": "Uploaded.png"}

    upload.recover = recover
    args["uploader"] = upload
    with pytest.raises(SystemExit):
        photo_backfill_apply.apply_manifest(manifest, **args)
    result = photo_backfill_apply.apply_manifest(manifest, **args, resume=True)
    assert len(uploads) == len(recovered) == 1
    assert recovered[0]["sha256"] == VERIFIED["sha256"]
    assert result["results"][0]["applied"]


def test_unknown_upload_outcome_never_blindly_reuploads():
    manifest, args = env()
    uploads = []

    def upload(candidate):
        uploads.append(candidate)
        raise SystemExit("remote outcome unknown")

    args["uploader"] = upload
    with pytest.raises(SystemExit):
        photo_backfill_apply.apply_manifest(manifest, **args)
    result = photo_backfill_apply.apply_manifest(manifest, **args, resume=True)
    assert len(uploads) == 1
    assert result["results"][0]["hold_reason"] == "upload_outcome_unknown"
    assert photo_backfill_apply._prior_payload(manifest["manifest_hash"], "page:7")["upload_intent"]


def test_receipt_is_saved_before_photo_patch(monkeypatch):
    manifest, args = env()

    def crash(*a, **kw):
        raise SystemExit("crashed before patch")

    patch_photo_dependency(monkeypatch, "apply_photo_field", crash)
    with pytest.raises(SystemExit):
        photo_backfill_apply.apply_manifest(manifest, **args)
    receipt = photo_backfill_apply._prior_payload(manifest["manifest_hash"], "page:7")
    assert receipt["filename"] == "Uploaded.png"
    assert receipt["sha256"] == VERIFIED["sha256"]
    assert receipt["stage"] == "uploaded"


def test_lease_reclaim_fences_the_previous_holder(monkeypatch):
    manifest, _args = env()
    item = manifest["items"][0]
    clock = [1000.0]
    patch_photo_dependency(monkeypatch, "_now", lambda: clock[0])
    first = photo_backfill_manifest._claim_apply(item, manifest["manifest_hash"], "page:7", None)
    assert first
    # A different manifest cannot bypass the document lease.
    assert photo_backfill_manifest._claim_apply(item, "another-manifest", "page:7", None) is None
    clock[0] += photo_backfill_manifest._APPLY_LEASE_SEC + 1
    second = photo_backfill_manifest._claim_apply(item, manifest["manifest_hash"], "page:7", None)
    assert second and first != second
    context = photo_backfill_manifest._APPLY_LEASE.set(first)
    try:
        with pytest.raises(ValueError, match="photo_apply_lease_lost"):
            photo_backfill_manifest._assert_apply_lease()
        with pytest.raises(ValueError, match="photo_apply_lease_lost"):
            photo_backfill_apply._remember(manifest["manifest_hash"], "page:7", "held", {})
    finally:
        photo_backfill_manifest._APPLY_LEASE.reset(context)
    assert photo_backfill_apply._prior_payload(manifest["manifest_hash"], "page:7") is None


def test_legacy_empty_id_is_backfilled_but_other_product_is_rejected():
    snapshot = PageSnapshot("Intel Core i5-12400", False, None, None, "", "u", None, 0)
    product = {"category": "cpu", "manufacturer": "Intel", "model": "Core i5-12400"}
    jid = photo_acquisition.open_for_document(PRINCIPAL, snapshot, product)
    with photo_pipeline.connect() as conn:
        conn.execute("UPDATE image_jobs SET product_id='' WHERE job_id=?", (jid,))
    photo_acquisition.open_for_document(PRINCIPAL, snapshot, product)
    assert photo_views.public_job(jid)["product_id"] == "cpu:intel:corei512400"
    with pytest.raises(ValueError, match="image_job_not_owned"):
        photo_jobs.require_image_job(
            jid, PRINCIPAL.username, PRINCIPAL.account_id, PRINCIPAL.wiki_id, "cpu:intel:another"
        )


def test_default_uploader_recovers_actual_name_and_repairs_provenance(monkeypatch):
    from types import SimpleNamespace

    import app.images.candidates as images
    from app.images import rights as image_rights
    from app.images.authority import record_review
    from app.integrations.http import FetchResult
    from app.integrations.mediawiki.api import WikiApi

    patch_tool_dependency(monkeypatch, "_draft_principal", lambda session: PRINCIPAL)
    evidence = photo_judgment.judge_rights(VERIFIED)["evidence"]
    row = candidate_store.save_image_candidate(
        {
            "owner": PRINCIPAL.username,
            "account_id": PRINCIPAL.account_id,
            "wiki_id": PRINCIPAL.wiki_id,
            "product_id": "cpu:intel:corei512400",
            "source_page_url": VERIFIED["source_page_url"],
            "image_url": VERIFIED["image_url"],
            "match_evidence": "i5-12400",
            "match_status": "verified",
            "rights_status": "verified",
            "rights_evidence": evidence,
            "rights_holder": VERIFIED["rights_holder"],
            "reuse_basis": VERIFIED["reuse_basis"],
            "reuse_basis_type": VERIFIED["reuse_basis_type"],
            "license_name": VERIFIED["license_name"],
            "license_url": VERIFIED["license_url"],
            "attribution_text": VERIFIED["attribution_text"],
            "review_status": "pending_review",
            "status": "validated",
            "sha256": VERIFIED["sha256"],
        }
    )
    record_review(
        SimpleNamespace(username=PRINCIPAL.username, is_admin=True),
        PRINCIPAL,
        row["candidate_id"],
        decision="approved",
        reason="Fixture licence and model inspected",
    )
    monkeypatch.setattr(
        image_rights,
        "fetch",
        lambda url, **kwargs: FetchResult(url, 200, {}, VERIFIED["html"].encode()),
    )
    patch_photo_dependency(
        monkeypatch,
        "default_html_fetcher",
        lambda url: {"url": url, "status": 200, "text": VERIFIED["html"]},
    )
    with connect() as conn:
        job_id = photo_jobs._insert_job(
            conn,
            account_id=PRINCIPAL.account_id,
            wiki_id=PRINCIPAL.wiki_id,
            owner=PRINCIPAL.username,
            key="page:12400",
            product_id="cpu:intel:corei512400",
            title="i5-12400",
            page_id=12400,
            review=0,
            created_at=1.0,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            ('{"identity": {"model_number": "i5-12400"}}', job_id),
        )
    intent = {**VERIFIED, "product_id": "cpu:intel:corei512400", "rights_evidence": evidence}
    calls = []
    monkeypatch.setattr(
        images,
        "fetch_external_image",
        lambda url: (b"actual image", {"sha256": VERIFIED["sha256"], "status": "validated"}),
    )

    def query(self, **kw):
        calls.append(kw)
        return {"query": {"allimages": [{"name": "Uploaded.png"}]}}

    monkeypatch.setattr(WikiApi, "get", query)
    _manifest_, args = env()
    patch_photo_dependency(monkeypatch, "default_file_lookup", args["file_lookup"])
    repaired = []
    monkeypatch.setattr(
        photo_upload,
        "_ensure_provenance",
        lambda name, text, **kw: repaired.append((name, text)) or True,
    )
    uploader = photo_upload.default_uploader(
        SimpleNamespace(username="alice", wiki_cookies={"session": "private"}),
        "Intel Core i5-12400",
    )
    result = uploader.recover({**intent, "page_title": "Intel Core i5-12400"})
    assert result == {"filename": "Uploaded.png"}
    assert calls[0]["list"] == "allimages" and calls[0]["aisha1"]
    assert repaired and "CC BY 4.0" in repaired[0][1]
    # Byte changes at the source cannot recover an unrelated file.
    with pytest.raises(PermissionError):
        uploader.recover({**intent, "sha256": "b" * 64})


def test_process_death_after_upload_recovers_after_lease_expiry(monkeypatch, tmp_path):
    import multiprocessing
    import os

    ctx = multiprocessing.get_context("fork")
    manifest, args = env()
    clock = [photo_timeutil.now()]
    patch_photo_dependency(monkeypatch, "_now", lambda: clock[0])
    uploaded_file = tmp_path / "remote-upload"

    def upload(candidate):
        uploaded_file.write_text(candidate["sha256"])
        os._exit(41)

    def recover(intent):
        assert uploaded_file.read_text() == intent["sha256"]
        return {"filename": "Uploaded.png"}

    upload.recover = recover
    args["uploader"] = upload
    child = ctx.Process(target=lambda: photo_backfill_apply.apply_manifest(manifest, **args))
    child.start()
    child.join(10)
    try:
        assert child.exitcode == 41
        assert uploaded_file.exists()
        receipt = photo_backfill_apply._prior_payload(manifest["manifest_hash"], "page:7")
        assert receipt["upload_intent"]["sha256"] == VERIFIED["sha256"]
        assert (
            photo_backfill_apply.apply_manifest(manifest, **args, resume=True)["results"][0][
                "skipped"
            ]
            == "locked"
        )
        clock[0] += photo_backfill_manifest._APPLY_LEASE_SEC + 1
        assert photo_backfill_apply.apply_manifest(manifest, **args, resume=True)["results"][0][
            "applied"
        ]
    finally:
        if child.is_alive():
            child.terminate()
            child.join()


def test_resume_recovers_a_write_that_landed_before_the_checkpoint():
    text = TEXT.replace("}}", "|사진=Landed.png}}")
    writes = []
    result = photo_backfill_apply.apply_manifest(
        _manifest(
            [
                {
                    **_item(7, "Intel Core i5-12400"),
                    "product_id": "cpu:intel:corei512400",
                    "latest_revision_id": 3,
                    "body_hash": "old",
                    "account_id": PRINCIPAL.account_id,
                    "wiki_id": PRINCIPAL.wiki_id,
                    "owner": PRINCIPAL.username,
                }
            ]
        ),
        reader=lambda page_id, title: _page(
            revision_id=9,
            body_hash="new",
            wikitext=text,
            observed={"filename": "Landed.png", "sha256": "a" * 64},
        ),
        writer=lambda *args: writes.append(args),
        file_lookup=lambda name: {
            "observed_file_status": "verified",
            "url": "https://wiki.test/Landed.png",
            "filename": name,
            "sha256": "a" * 64,
            "transient": False,
        },
        renderer=lambda body: body,
        uploader=lambda candidate: (_ for _ in ()).throw(AssertionError("upload")),
        resume=True,
    )
    assert writes == []
    assert result["results"][0]["filename"] == "Landed.png"
    assert result["results"][0].get("already") or result["results"][0].get("applied")


def test_unidentified_revision_is_checkpointed_and_not_retried():
    item = {"base_revision_id": 731}
    manifest = _manifest([item])

    def run():
        return photo_backfill_apply.apply_manifest(
            manifest,
            reader=lambda *args: (_ for _ in ()).throw(AssertionError("read")),
            writer=lambda *args: (_ for _ in ()).throw(AssertionError("write")),
            file_lookup=lambda name: {"observed_file_status": "missing"},
            renderer=lambda body: body,
            uploader=lambda candidate: (_ for _ in ()).throw(AssertionError("upload")),
            batch=5,
            resume=True,
        )

    first = run()
    second = run()
    assert first["results"][0]["hold_reason"] == "ambiguous_target"
    assert second["results"] == []
    assert second["processed"] == 0
    assert second["coverage"][0]["state"] == "held"
    assert second["coverage"][0]["target_key"].startswith("unidentified:")


def test_upload_is_not_repeated_when_the_wiki_write_is_lost():
    observed = dict(VERIFIED)
    observed["filename"] = ""
    uploads = []
    writes = []

    def writer(title, text, revision):
        writes.append(text)
        if len(writes) == 1:
            raise RuntimeError("lost response")
        return {"revision_id": 4, "wikitext": text, "page_title": title}

    def lookup(name):
        if name == "Once.png":
            return {
                "observed_file_status": "verified",
                "filename": name,
                "url": "https://wiki.test/Once.png",
                "sha256": VERIFIED["sha256"],
                "transient": False,
            }
        return {"observed_file_status": "missing", "transient": False}

    manifest = _manifest(
        [{**_item(7, "Intel Core i5-12400"), "product_id": "cpu:intel:corei512400"}]
    )
    kwargs = dict(
        reader=lambda page_id, title: _page(observed=observed),
        writer=writer,
        file_lookup=lookup,
        renderer=lambda body: body,
        uploader=lambda candidate: uploads.append(candidate["sha256"]) or {"filename": "Once.png"},
        batch=1,
        resume=True,
    )
    with pytest.raises(RuntimeError, match="lost response"):
        photo_backfill_apply.apply_manifest(manifest, **kwargs)
    result = photo_backfill_apply.apply_manifest(manifest, **kwargs)
    assert uploads == [VERIFIED["sha256"]]
    assert len(writes) == 2
    assert result["results"][0]["applied"] is True


def test_complete_without_a_filename_is_rejected():
    with pytest.raises(ValueError, match="invalid_photo_transition"):
        photo_backfill_apply._remember("manifest", "page:1", "complete", {"evidence": "x"})


def test_seventy_two_targets_stay_in_the_coverage_report():
    items = [_item(number) for number in range(1, 72)]
    items.append({"base_revision_id": 802})
    manifest = _manifest(items)
    seen = []
    coverage = []
    for _ in range(20):
        result = photo_backfill_apply.apply_manifest(
            manifest,
            reader=lambda page_id, title: _page(
                page_id=page_id,
                page_title=title,
                product_id=f"cpu:item:{page_id}",
                observed={},
            ),
            writer=lambda *args: (_ for _ in ()).throw(AssertionError("write")),
            file_lookup=lambda name: {"observed_file_status": "missing"},
            renderer=lambda text: text,
            uploader=lambda candidate: (_ for _ in ()).throw(AssertionError("upload")),
            batch=5,
            resume=True,
        )
        coverage = result["coverage"]
        if result["processed"] == 0:
            break
        seen.extend(item["target_key"] for item in result["results"])
    assert len(coverage) == 72
    assert {row["state"] for row in coverage} == {"held"}
    assert len(seen) == 72
    assert len({row["target_key"] for row in coverage}) == 72
