"""Offline E2E: real registration/decoding/matching/grants/review/upload/checkpoint paths.

Only the external HTTP and MediaWiki boundaries are mocked. No production Wiki is used.
"""

import asyncio
import hashlib
import io
import json
import time
from types import SimpleNamespace

import pytest
from PIL import Image

import app.images.backfill_apply as photo_backfill_apply
import app.images.backfill_manifest as photo_backfill_manifest
import app.images.candidates_store as candidate_store
import app.images.jobs as photo_jobs
import app.images.judgment as photo_judgment
import app.images.photo_field as photo_photo_field
import app.images.upload as photo_upload
import app.mcp_server.tools.images as _deps_mcp_server_tools_images
from app.core.config import settings
from app.core.principal import DraftPrincipal
from app.images import authority as image_authority
from app.images import candidates as images
from app.images import flow as photo_flow
from app.images import rights as image_rights
from app.images.authority import current_review, record_review
from app.images.management import job_detail, list_jobs, pipeline_metrics
from app.integrations.http import FetchResult
from app.integrations.mediawiki import uploads
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from app.mcp_server.main import mcp
from app.storage.pipeline import connect
from tests.image_samples import png
from tests.mcp_server.test_plugin import _stub_tool_auth
from tests.support.photo_dependencies import patch_photo_dependency
from tests.support.tool_dependencies import patch_tool_dependency

P = DraftPrincipal("alice", "test-wiki", 1, "test-account")
ADMIN = SimpleNamespace(username="alice", is_admin=True)
PRODUCT = "psu:maker:u750"
SOURCE = "https://maker.example/u750"
URL = "https://cdn.example/u750.png"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
HTML = f'<article><img src="{URL}" alt="U-750"><p>U-750 Photo by Maker</p><a href="{LICENSE}">CC BY 4.0</a></article>'
TEXT = "{{PSU|이름=U-750|제조사=Maker|사진=}}\n== 개요 ==\n원래 본문이다.\n[[분류:PSU]]"


class MockWiki:
    def __init__(self):
        self.files = {}
        self.upload_count = 0
        self.revision = 7
        self.text = TEXT
        self.write_count = 0
        self.mode = ""
        self.after_upload = None
        self.description_writes = 0

    def upload(self, stream, *, filename, description="", **kwargs):
        self.upload_count += 1
        if self.mode == "timeout_before_write":
            self.mode = ""
            raise TimeoutError("request never reached MediaWiki")
        if self.mode == "wiki_unavailable":
            self.mode = ""
            raise WikiUnavailableError("wiki maintenance")
        self.files[filename] = {
            "content": stream.read(),
            "description": description if self.mode != "provenance_failure" else "",
        }
        if self.after_upload:
            self.after_upload()
        if self.mode == "lost_response":
            self.mode = ""
            raise TimeoutError("remote upload saved but response lost")
        if self.mode == "wrong_bytes":
            out = io.BytesIO()
            Image.new("RGB", (640, 480), "blue").save(out, format="PNG")
            self.files[filename]["content"] = out.getvalue()
        return {"result": "Success", "filename": filename}

    def file_snapshot(self, title, **kwargs):
        name = title.removeprefix("File:")
        row = self.files.get(name)
        return PageSnapshot(
            title,
            bool(row),
            1,
            "t",
            row["description"] if row else "",
            "https://wiki.test/" + title,
        )

    def file_write(self, title, text, **kwargs):
        if self.mode == "provenance_failure":
            raise WikiApiError("description failed", code="editconflict")
        self.description_writes += 1
        self.files[title.removeprefix("File:")]["description"] = text
        return PageSnapshot(title, True, 2, "t", text, "https://wiki.test/" + title)

    def lookup(self, name):
        row = self.files.get(name)
        if row is None:
            return {"observed_file_status": "missing", "filename": name, "transient": False}
        return {
            "observed_file_status": "verified",
            "filename": name,
            "sha256": hashlib.sha256(row["content"]).hexdigest(),
            "url": "https://wiki.test/files/" + name,
            "transient": False,
        }

    def info(self, name):
        row = self.files.get(name)
        if not row:
            return {"status": "failed", "error_code": "missing"}
        with Image.open(io.BytesIO(row["content"])) as image:
            width, height = image.size
        return {
            "status": "verified",
            "error_code": None,
            "filename": name,
            "mime": "image/png",
            "width": width,
            "height": height,
        }

    def writer(self, title, text, revision):
        self.write_count += 1
        if self.mode == "article_failure":
            self.mode = ""
            raise ConnectionError("article save failed")
        if self.mode == "other_photo":
            self.mode = ""
            self.files["Human.png"] = {"content": png(700, 500), "description": "Human"}
            self.text = TEXT.replace("|사진=", "|사진=Human.png")
            self.revision += 1
            raise WikiApiError("other user edited", code="editconflict")
        if revision != self.revision:
            raise WikiApiError("revision conflict", code="editconflict")
        assert photo_photo_field.same_non_photo(self.text, text)
        self.text = text
        self.revision += 1
        return {"revision_id": self.revision, "wikitext": self.text, "page_title": title}


@pytest.fixture
def pipeline(monkeypatch):
    _stub_tool_auth(monkeypatch, groups=["*", "user", "sysop"])
    wiki = MockWiki()
    original = {"content": png(640, 480), "html": HTML}
    monkeypatch.setattr(
        images,
        "fetch",
        lambda url, **kwargs: FetchResult(
            url, 200, {"content-type": "image/png"}, original["content"]
        ),
    )
    monkeypatch.setattr(
        image_rights,
        "fetch",
        lambda url, **kwargs: FetchResult(url, 200, {}, original["html"].encode()),
    )
    patch_photo_dependency(
        monkeypatch,
        "default_html_fetcher",
        lambda url: {"url": url, "status": 200, "text": original["html"]},
    )
    monkeypatch.setattr(uploads, "user_site", lambda cookies: wiki)
    monkeypatch.setattr(uploads, "get_page_snapshot", wiki.file_snapshot)
    monkeypatch.setattr(uploads, "update_page", wiki.file_write)
    monkeypatch.setattr(photo_flow, "verify_wiki_file", wiki.info)
    patch_photo_dependency(monkeypatch, "default_file_lookup", wiki.lookup)

    def query(self, **kwargs):
        assert kwargs["list"] == "allimages"
        return {
            "query": {
                "allimages": [
                    {"name": name}
                    for name, row in wiki.files.items()
                    if hashlib.sha1(row["content"]).hexdigest() == kwargs["aisha1"]
                ]
            }
        }

    monkeypatch.setattr(WikiApi, "get", query)
    with connect() as conn:
        jid = photo_jobs._insert_job(
            conn,
            account_id=P.account_id,
            wiki_id=P.wiki_id,
            owner=P.username,
            key="page:7",
            product_id=PRODUCT,
            title="Maker U-750",
            page_id=7,
            review=0,
            created_at=1,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (
                json.dumps(
                    {"identity": {"model": "U-750", "model_number": "U-750"}, "candidates": []}
                ),
                jid,
            ),
        )
    kwargs = {
        "product_id": PRODUCT,
        "source_page_url": SOURCE,
        "image_url": URL,
        "match_evidence": "server caption U-750",
        "rights_holder": "Maker",
        "reuse_basis": "CC BY 4.0",
        "reuse_basis_type": "creative_commons",
        "license_name": "CC BY 4.0",
        "license_url": LICENSE,
        "attribution_text": "Photo by Maker",
        "acquisition_job_id": jid,
        "account_id": P.account_id,
        "wiki_id": P.wiki_id,
    }
    row = images.register_external_candidate("alice", **kwargs)
    assert row["match_status"] == row["rights_status"] == "verified"
    approved = record_review(
        ADMIN,
        P,
        row["candidate_id"],
        decision="approved",
        reason="Fixture file/model/public CC grant inspected",
    )
    assert approved["decision"] == "approved"

    def upload():
        return asyncio.run(
            mcp._tool_manager._tools["upload_image_candidate"].fn(
                row["candidate_id"], "Maker U-750"
            )
        )

    def apply(name, *, resume=False):
        observed = photo_judgment.parse_html_observation(
            original["html"], SOURCE, {"model_number": "U-750"}
        )
        photo_judgment._validate_observation(observed, images.fetch_external_image)
        observed.update(filename=name, candidate_id=row["candidate_id"], product_id=PRODUCT)

        def reader(*args):
            return {
                "owner": P.username,
                "account_id": P.account_id,
                "wiki_id": P.wiki_id,
                "page_id": 7,
                "page_title": "Maker U-750",
                "revision_id": wiki.revision,
                "wikitext": wiki.text,
                "body_hash": "fixed-fixture-hash",
                "product_id": PRODUCT,
                "product": {"model": "U-750", "model_number": "U-750"},
                "observed": observed,
            }

        manifest = photo_backfill_manifest.canonical_manifest(
            {
                "items": [
                    {
                        "owner": P.username,
                        "account_id": P.account_id,
                        "wiki_id": P.wiki_id,
                        "page_id": 7,
                        "page_title": "Maker U-750",
                        "product_id": PRODUCT,
                        "latest_revision_id": 7,
                        "body_hash": "fixed-fixture-hash",
                    }
                ]
            }
        )
        return photo_backfill_apply.apply_manifest(
            manifest,
            reader=reader,
            writer=wiki.writer,
            file_lookup=wiki.lookup,
            renderer=lambda text: text,
            uploader=photo_upload.default_uploader(
                tools._session(tools.WRITE_SCOPE), "Maker U-750"
            ),
            batch=1,
            resume=resume,
        )

    return SimpleNamespace(
        wiki=wiki,
        original=original,
        row=row,
        register=lambda: images.register_external_candidate("alice", **kwargs),
        upload=upload,
        apply=apply,
        jid=jid,
    )


def test_real_pipeline_registers_checks_approves_uploads_and_reflects(pipeline):
    p = pipeline
    assert p.register()["candidate_id"] == p.row["candidate_id"]
    uploaded = p.upload()
    assert uploaded["status"] == "verified"
    name = uploaded["filename"]
    assert "CC BY 4.0" in p.wiki.files[name]["description"]
    result = p.apply(name)
    assert result["results"][0]["applied"]
    assert photo_photo_field.same_non_photo(TEXT, p.wiki.text)
    assert p.apply(name, resume=True)["results"][0]["skipped"] == "already_complete"
    assert p.wiki.upload_count == 1 and p.wiki.write_count == 1


def test_lost_upload_response_recovers_without_a_second_upload(pipeline):
    p = pipeline
    p.wiki.mode = "lost_response"
    assert p.upload()["error_code"] == "upload_outcome_unknown"
    result = p.upload()
    assert result["status"] == "verified"
    assert p.wiki.upload_count == 1
    assert p.apply(result["filename"])["results"][0]["applied"]


def test_provenance_failure_repairs_the_file_without_uploading_again(pipeline):
    p = pipeline
    p.wiki.mode = "provenance_failure"
    failed = p.upload()
    assert failed["error_code"] == "provenance_write_failed"
    assert failed["filename"]
    p.wiki.mode = ""
    recovered = p.upload()
    assert recovered["status"] == "verified"
    assert "CC BY 4.0" in p.wiki.files[recovered["filename"]]["description"]
    assert p.wiki.upload_count == 1


def test_source_hash_change_blocks_before_mediawiki_upload(pipeline):
    p = pipeline
    p.original["content"] = png(641, 480)
    assert p.upload()["file_validation"]["result"] == "image_changed"
    assert not p.wiki.files


def test_wiki_hash_mismatch_cannot_be_marked_verified(pipeline):
    p = pipeline
    p.wiki.mode = "wrong_bytes"
    assert p.upload()["error_code"] == "file_hash_mismatch"
    assert p.wiki.text == TEXT


def test_article_failure_resumes_from_uploaded_file(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.mode = "article_failure"
    with pytest.raises(ConnectionError):
        p.apply(name)
    assert p.wiki.text == TEXT
    assert p.apply(name, resume=True)["results"][0]["applied"]
    assert p.wiki.upload_count == 1


def test_revision_conflict_preserves_the_other_users_photo(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.mode = "other_photo"
    result = p.apply(name)
    assert result["results"][0]["hold_reason"] == "existing_photo_preserved"
    assert photo_photo_field.photo_value(p.wiki.text) == "Human.png"
    assert photo_photo_field.same_non_photo(TEXT, p.wiki.text)


def test_duplicate_inflight_request_cannot_upload_twice(pipeline):
    p = pipeline
    nested = []
    p.wiki.after_upload = lambda: nested.append(p.upload())
    assert p.upload()["status"] == "verified"
    assert nested[0]["error_code"] == "image_upload_already_running"
    assert p.wiki.upload_count == 1


def test_reflection_updates_the_scoped_job_and_operation_detail(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    assert p.apply(name)["results"][0]["applied"]
    detail = job_detail(P, p.jid)
    assert detail["processing_status"] == "completed"
    assert detail["wiki_filename"] == name
    assert detail["result_revision_id"] == p.wiki.revision
    assert detail["candidates"][0]["candidate_id"] == p.row["candidate_id"]


def test_unapproved_recovery_cannot_repair_provenance_or_change_a_page(pipeline):
    p = pipeline
    p.wiki.mode = "lost_response"
    assert p.upload()["error_code"] == "upload_outcome_unknown"
    record_review(
        SimpleNamespace(username="alice", is_admin=True),
        P,
        p.row["candidate_id"],
        decision="revoked",
        reason="Grant withdrawn",
    )
    assert p.upload()["error_code"] == "image_admin_approval_required"
    assert p.wiki.upload_count == 1
    assert p.wiki.text == TEXT


def test_download_interruption_never_starts_an_upload(pipeline, monkeypatch):
    from app.integrations.http import FetchError

    def interrupted(url, **kwargs):
        raise FetchError("FETCH_TIMEOUT", "download interrupted")

    monkeypatch.setattr(images, "fetch", interrupted)
    assert pipeline.upload()["file_validation"]["result"] == "download_failed"
    assert pipeline.wiki.upload_count == 0


def test_nonempty_photo_field_is_preserved_even_when_its_file_is_missing(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.text = TEXT.replace("|사진=", "|사진=MissingHumanFile.png")
    result = p.apply(name)
    assert result["results"][0]["hold_reason"] == "existing_photo_preserved"
    assert photo_photo_field.photo_value(p.wiki.text) == "MissingHumanFile.png"
    assert p.wiki.write_count == 0


def test_administrator_reviewed_private_grant_uploads_with_public_audit_reference_only(pipeline):
    p = pipeline
    candidate_store.update_image_candidate(
        p.row["candidate_id"],
        rights_status="needs_review",
        reuse_basis_type="unknown",
        reuse_basis="unconfirmed",
        license_url="",
        license_name="",
        status="rights_review_required",
    )
    p.original["html"] = (
        f'<article><img src="{URL}" alt="U-750"><p>U-750 Photo by Maker</p></article>'
    )
    evidence = {
        "kind": "explicit_permission",
        "document_id": "private:maker-letter-7",
        "rights_holder": "Maker",
        "grantor": "Maker rights administrator",
        "permission_date": "2026-11-03",
        "image_sha256": p.row["sha256"],
        "purpose": "SFFWiki representative image",
        "redistribution": True,
        "modification": True,
        "attribution": "Photo by Maker",
        "withdrawal_terms": "Written revocation",
    }
    approved = record_review(
        ADMIN,
        P,
        p.row["candidate_id"],
        decision="approved",
        reason="Permission document inspected",
        evidence=evidence,
    )
    result = p.upload()
    assert result["status"] == "verified"
    description = p.wiki.files[result["filename"]]["description"]
    assert approved["evidence_id"] in description
    assert "private:maker-letter-7" not in description
    assert "Written permission" in description


def _candidate(p):
    return candidate_store.get_image_candidate(p.row["candidate_id"], "alice")


def _hold_upload_lease():
    with connect() as conn:
        conn.execute("UPDATE image_upload_receipts SET lease_until=?", (time.time() + 300,))


def _release_upload_lease():
    with connect() as conn:
        conn.execute("UPDATE image_upload_receipts SET lease_until=0")


def test_absent_file_is_uploaded_again_after_an_unwritten_attempt(pipeline):
    p = pipeline
    p.wiki.mode = "timeout_before_write"
    assert p.upload()["error_code"] == "upload_outcome_unknown"
    assert not p.wiki.files
    result = p.upload()
    assert result["status"] == "verified"
    assert p.wiki.upload_count == 2
    assert list(p.wiki.files) == [result["filename"]]


def test_duplicate_request_does_not_fail_an_abandoned_upload(pipeline):
    p = pipeline
    p.wiki.mode = "timeout_before_write"
    p.upload()
    _hold_upload_lease()
    assert p.upload()["error_code"] == "image_upload_already_running"
    stored = _candidate(p)
    assert stored["error_code"] == "upload_outcome_unknown"
    _release_upload_lease()
    assert p.upload()["status"] == "verified"


def test_duplicate_request_cannot_erase_a_completed_upload(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    _hold_upload_lease()
    assert p.upload()["error_code"] == "image_upload_already_running"
    stored = _candidate(p)
    assert stored["status"] == "verified"
    assert stored["wiki_filename"] == name


def test_failed_recovery_keeps_the_recorded_filename(pipeline, monkeypatch):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.files[name]["content"] = png(650, 480)

    def unavailable(self, **kwargs):
        raise WikiUnavailableError("wiki maintenance")

    monkeypatch.setattr(WikiApi, "get", unavailable)
    assert p.upload()["error_code"] == "upload_outcome_unknown"
    assert _candidate(p)["wiki_filename"] == name


def test_mediawiki_failure_releases_the_upload_lease(pipeline):
    p = pipeline
    p.wiki.mode = "wiki_unavailable"
    assert p.upload()["error_code"] == "upload_outcome_unknown"
    assert _candidate(p)["error_code"] == "upload_outcome_unknown"
    assert p.upload()["status"] == "verified"


def test_transient_source_failure_does_not_fail_the_candidate(pipeline, monkeypatch):
    from app.integrations.http import FetchError

    p = pipeline
    healthy = images.fetch

    def interrupted(url, **kwargs):
        raise FetchError("FETCH_TIMEOUT", "download interrupted")

    monkeypatch.setattr(images, "fetch", interrupted)
    assert p.upload()["file_validation"]["result"] == "download_failed"
    stored = _candidate(p)
    assert stored["status"] != "failed"
    assert json.loads(stored["file_validation_json"])["result"] == "download_failed"
    monkeypatch.setattr(images, "fetch", healthy)
    assert p.upload()["status"] == "verified"


def test_source_failure_keeps_an_uncertain_upload_recoverable(pipeline, monkeypatch):
    p = pipeline
    healthy = images.fetch
    p.wiki.mode = "lost_response"
    p.upload()
    monkeypatch.setattr(images, "fetch", lambda url, **kwargs: FetchResult(url, 404, {}, b""))
    p.upload()
    assert _candidate(p)["error_code"] == "upload_outcome_unknown"
    monkeypatch.setattr(images, "fetch", healthy)
    assert p.upload()["status"] == "verified"
    assert p.wiki.upload_count == 1


def test_reapproval_resumes_an_upload_revoked_at_the_last_moment(pipeline, monkeypatch):
    p = pipeline
    admin = SimpleNamespace(username="alice", is_admin=True)
    fetched = _deps_mcp_server_tools_images.candidate_payload

    def revoked_after_first_check(candidate):
        record_review(admin, P, candidate["candidate_id"], decision="revoked", reason="Withdrawn")
        return fetched(candidate)

    patch_tool_dependency(monkeypatch, "candidate_payload", revoked_after_first_check)
    assert p.upload()["error_code"] == "image_admin_approval_required"
    assert p.wiki.upload_count == 0
    patch_tool_dependency(monkeypatch, "candidate_payload", fetched)
    record_review(admin, P, p.row["candidate_id"], decision="approved", reason="Grant restored")
    assert p.upload()["status"] == "verified"
    assert p.wiki.upload_count == 1


def test_manifest_retry_uploads_when_the_interrupted_write_is_absent(pipeline, monkeypatch):
    p = pipeline
    monkeypatch.setattr(settings, "PHOTO_BACKFILL_RETRY_SEC", 0)
    p.wiki.mode = "timeout_before_write"
    held = p.apply("u750.png")["results"][0]
    assert held["hold_reason"] == "upload_failed"
    assert not p.wiki.files
    assert p.apply("u750.png", resume=True)["results"][0]["applied"]
    assert p.wiki.upload_count == 2
    assert photo_photo_field.photo_value(p.wiki.text)


def _grant_written_permission(p, **fields):
    candidate_store.update_image_candidate(
        p.row["candidate_id"],
        rights_status="needs_review",
        reuse_basis_type="unknown",
        reuse_basis="unconfirmed",
        license_url="",
        license_name="",
        status="rights_review_required",
    )
    return record_review(
        ADMIN,
        P,
        p.row["candidate_id"],
        decision="approved",
        reason="Permission document inspected",
        evidence={
            "kind": "explicit_permission",
            "document_id": "private:maker-letter-7",
            "rights_holder": "Maker",
            "grantor": "Maker rights administrator",
            "permission_date": "2026-11-03",
            "image_sha256": p.row["sha256"],
            "purpose": "SFFWiki representative image",
            "redistribution": True,
            "modification": True,
            "attribution": "Photo by Maker",
            "withdrawal_terms": "Written revocation",
            **fields,
        },
    )


@pytest.mark.parametrize("decision", ["revoked", "rejected", "held"])
def test_withdrawn_written_permission_clears_stored_rights(pipeline, decision):
    p = pipeline
    _grant_written_permission(p)
    assert _candidate(p)["rights_status"] == "verified"
    record_review(ADMIN, P, p.row["candidate_id"], decision=decision, reason="Grant withdrawn")
    stored = _candidate(p)
    assert stored["rights_status"] == "needs_review"
    assert stored["status"] == "rights_review_required"
    assert pipeline_metrics(P)["rights_verified"]["count"] == 0
    assert p.upload()["error_code"] == "rights_review_required"
    assert p.wiki.upload_count == 0


def test_reissued_written_permission_restores_upload(pipeline):
    p = pipeline
    _grant_written_permission(p)
    record_review(ADMIN, P, p.row["candidate_id"], decision="revoked", reason="Grant withdrawn")
    _grant_written_permission(p)
    assert p.upload()["status"] == "verified"


def test_revocation_keeps_the_record_of_a_completed_upload(pipeline):
    p = pipeline
    _grant_written_permission(p)
    name = p.upload()["filename"]
    record_review(ADMIN, P, p.row["candidate_id"], decision="revoked", reason="Grant withdrawn")
    stored = _candidate(p)
    assert stored["rights_status"] == "needs_review"
    assert stored["status"] == "verified"
    assert stored["wiki_filename"] == name


def test_public_license_status_survives_an_administrator_hold(pipeline):
    p = pipeline
    record_review(ADMIN, P, p.row["candidate_id"], decision="held", reason="Needs a second look")
    assert _candidate(p)["rights_status"] == "verified"
    assert not job_detail(P, p.jid)["candidates"][0]["administrator_approved"]


def test_expired_written_permission_is_not_reported_as_verified(pipeline, monkeypatch):
    p = pipeline
    _grant_written_permission(p, expires_at=time.time() + 60)
    assert pipeline_metrics(P)["rights_verified"]["count"] == 1
    later = time.time() + 120
    monkeypatch.setattr(image_authority.time, "time", lambda: later)
    assert pipeline_metrics(P)["rights_verified"]["count"] == 0
    assert job_detail(P, p.jid)["candidates"][0]["rights_status"] == "needs_review"


def test_operation_views_read_reviews_without_per_candidate_queries(pipeline, monkeypatch):
    p = pipeline
    expected = current_review(P, _candidate(p))
    assert expected

    def unexpected():
        raise AssertionError("per-candidate review query")

    monkeypatch.setattr(image_authority, "read_connection", unexpected)
    detail = job_detail(P, p.jid)
    assert detail["candidates"][0]["administrator_approved"]
    assert detail["administrator_approved"]
    assert list_jobs(P)["items"][0]["administrator_approved"]
    assert pipeline_metrics(P)["total_jobs"] == 1
