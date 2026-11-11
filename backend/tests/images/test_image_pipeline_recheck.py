"""Re-review regressions: image-scoped grants, use-time identity, provenance and durable state.

Reuses the offline E2E fixture. Only external HTTP and MediaWiki boundaries are mocked.
"""

import hashlib
import json
from pathlib import Path

import pytest

import app.images.acquisition as photo_acquisition
import app.images.candidates_store as candidate_store
import app.images.judgment as photo_judgment
import app.images.photo_field as photo_photo_field
import app.images.sources as photo_sources
import app.images.views as photo_views
import app.mcp_server.tools.images as _deps_mcp_server_tools_images
from app.core.config import settings
from app.images import candidates as images
from app.images.authority import audit_reviews, record_review
from app.images.runtime import run_history
from app.integrations.http import FetchResult
from app.integrations.mediawiki import uploads
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiUnavailableError
from app.storage.pipeline import connect, read_connection
from tests.image_samples import png
from tests.images.test_image_upload_e2e import (
    ADMIN,
    HTML,
    LICENSE,
    SOURCE,
    TEXT,
    URL,
    P,
    _grant_written_permission,
)
from tests.images.test_image_upload_e2e import pipeline as e2e_pipeline
from tests.support.photo_dependencies import patch_photo_dependency
from tests.support.tool_dependencies import patch_tool_dependency

pipeline = e2e_pipeline

OTHER = "https://cdn.example/other.png"
IDENTITY = {"model": "U-750", "model_number": "U-750"}
CREDIT = f'<p>U-750 Photo by Maker</p><a href="{LICENSE}">CC BY 4.0</a>'
NEIGHBOR = (
    f'<figure><img src="{OTHER}"><p>Other model Photo by Maker CC BY 4.0</p>'
    f'<a href="{LICENSE}">CC BY 4.0</a></figure>'
)
TARGETS = {
    "src": f'<img src="{URL}" alt="U-750">',
    "lazy": f'<img data-src="{URL}" alt="U-750">',
    "lazy_named": f'<img data-lazy-src="{URL}" alt="U-750">',
    "srcset": f'<img srcset="{URL} 2x" alt="U-750">',
    "picture": f'<picture><source srcset="{URL}"><img src="/fallback.png" alt="U-750"></picture>',
    "original": f'<a href="{URL}"><img src="/thumb.png" alt="U-750"></a>',
}


def rights_for(p, html):
    p.original["html"] = html
    return p.register()["rights_status"]


def judged(html, identity=None):
    identity = identity or IDENTITY
    rows = photo_sources.source_candidates(html, SOURCE, identity)
    return photo_judgment.judge_product_match(
        identity, next(r for r in rows if r["image_url"] == URL)
    )


def caption(text):
    return f'<figure><img src="{URL}" alt="U-750"><p>{text}</p></figure>'


def jsonld(model, image=URL):
    payload = {"@type": "Product", "model": model, "sku": model, "image": image}
    return f'<script type="application/ld+json">{json.dumps(payload)}</script>'


def stored(p):
    return candidate_store.get_image_candidate(p.row["candidate_id"], "alice")


def recheck(p):
    return json.loads(stored(p)["product_recheck_json"])


def receipt():
    with read_connection() as conn:
        row = conn.execute("SELECT * FROM image_upload_receipts").fetchone()
    return {**dict(row), "result": json.loads(row["result_json"])}


def set_lease(until):
    with connect() as conn:
        conn.execute("UPDATE image_upload_receipts SET lease_until=?", (until,))


def edit_count(wiki):
    return wiki.description_writes


# ─── A: a grant applies only to its own image ────────────────────────────────


@pytest.mark.parametrize("markup", TARGETS.values(), ids=TARGETS)
def test_neighbor_figure_grant_never_reaches_the_target(pipeline, markup):
    html = f"<article><figure>{markup}<p>U-750</p></figure>{NEIGHBOR}</article>"
    assert rights_for(pipeline, html) == "needs_review"


@pytest.mark.parametrize("markup", TARGETS.values(), ids=TARGETS)
def test_grant_in_the_target_figure_is_verified(pipeline, markup):
    html = f"<article><figure>{markup}{CREDIT}</figure>{NEIGHBOR}</article>"
    assert rights_for(pipeline, html) == "verified"


def test_footer_license_never_applies_to_the_image(pipeline):
    html = (
        f'<article><img src="{URL}" alt="U-750"><p>U-750 Photo by Maker</p></article>'
        f'<footer><p>Photo by Maker</p><a href="{LICENSE}">CC BY 4.0</a></footer>'
    )
    assert rights_for(pipeline, html) == "needs_review"


def test_image_inside_a_footer_gets_no_grant_from_it(pipeline):
    html = f'<footer><img src="{URL}" alt="U-750"><p>Photo by Maker</p><a href="{LICENSE}">CC BY 4.0</a></footer>'
    assert rights_for(pipeline, html) == "needs_review"


def test_multi_image_page_uses_only_the_exact_images_license(pipeline):
    sa = "https://creativecommons.org/licenses/by-sa/4.0/"
    own = f'<figure><img src="{URL}"><p>Photo by Maker</p><a href="{sa}">CC BY-SA 4.0</a></figure>'
    assert rights_for(pipeline, f"<article>{own}{NEIGHBOR}</article>") == "needs_review"


@pytest.mark.parametrize("name", ["CC BY-NC 4.0", "CC BY-ND 4.0"])
def test_nc_nd_hold_is_preserved_in_the_image_scope(pipeline, name):
    html = f"<figure>{TARGETS['src']}<p>Photo by Maker {name}</p><a href='{LICENSE}'>{name}</a></figure>"
    assert rights_for(pipeline, html) == "needs_review"


@pytest.mark.parametrize(
    "statement,expected",
    [
        ("All photos in this gallery by Maker, CC BY 4.0", "verified"),
        ("Photo by Maker, CC BY 4.0", "needs_review"),
    ],
)
def test_shared_grant_requires_an_explicit_scope(pipeline, statement, expected):
    html = (
        f'<figure><img src="{URL}" alt="U-750"><img src="{OTHER}" alt="U-750">'
        f'<figcaption>{statement} <a href="{LICENSE}">CC BY 4.0</a></figcaption></figure>'
    )
    assert rights_for(pipeline, html) == expected


# ─── C: a photo showing several models is not one model's photo ──────────────


def test_caption_with_two_models_is_held_with_the_evidence_kept():
    result = judged(caption("U-750 and U-850 Photo by Maker CC BY 4.0"))
    assert result["match_status"] == "needs_review"
    assert result["reason_code"] == "multiple_models"
    assert any(row.get("observed") == ["U-850"] for row in result["comparisons"])


def test_two_model_registration_is_not_verified(pipeline):
    pipeline.original["html"] = HTML.replace("U-750 Photo", "U-750 and U-850 Photo")
    assert pipeline.register()["match_status"] == "needs_review"


@pytest.mark.parametrize(
    "text",
    [
        "U-750/850 Photo by Maker",
        "U-750 and 850 Photo by Maker",
        "U-750 750W and 850W Photo by Maker",
        "U-750 ATX 3.0 and ATX 3.1 Photo by Maker",
        "U-750 from the U series Photo by Maker",
        "U-750 시리즈 공통 사진",
    ],
)
def test_shared_series_output_or_generation_photos_are_not_verified(text):
    assert judged(caption(text))["match_status"] != "verified"


def test_single_model_caption_stays_verified():
    assert judged(caption("U-750 Photo by Maker CC BY 4.0"))["match_status"] == "verified"


def test_name_number_and_sku_of_one_product_are_not_several_models():
    identity = {"model": "Unit 750", "model_number": "U-750", "sku": "PSU-750-KR"}
    text = "Unit 750 U-750 SKU PSU-750-KR Photo by Maker"
    assert judged(caption(text), identity)["match_status"] == "verified"


@pytest.mark.parametrize("text", ["U-750 ATX 3.1 750W 80PLUS Gold PCIe5 140mm", "U-750 12VHPWR"])
def test_specification_tokens_are_not_other_models(text):
    assert judged(caption(text))["match_status"] == "verified"


def test_neighbor_card_and_menu_models_are_not_mixed_into_the_caption():
    html = (
        '<nav><a href="/u850">U-850</a></nav><ul>'
        f'<li class="card"><img src="{URL}" alt="U-750"><p>U-750</p></li>'
        f'<li class="card"><img src="{OTHER}" alt="U-850"><p>U-850</p></li></ul>'
    )
    assert judged(html)["match_status"] == "verified"


def test_real_installation_photo_of_several_products_is_held():
    fixtures = Path(__file__).parents[1] / "fixtures" / "image_rights"
    metadata = json.loads((fixtures / "tklab-m319.json").read_text())
    identity = {"model": "T30", "model_number": "PH-F120T30"}
    rows = photo_sources.source_candidates(
        (fixtures / "tklab-o076.html").read_text(), metadata["source_page_url"], identity
    )
    observed = next(row for row in rows if row["image_url"] == metadata["image_url"])
    result = photo_judgment.judge_product_match(identity, observed)
    assert result["match_status"] == "needs_review"
    assert result["reason_code"] == "multiple_models"


def test_ai_evidence_alone_never_verifies():
    observed = {"caption": "U-750", "evidence_origin": "ai", "models": ["U-750"]}
    assert photo_judgment.judge_product_match(IDENTITY, observed)["match_status"] == "needs_review"


# ─── B: product identity is re-read immediately before any use ───────────────


def test_changed_product_identity_blocks_the_upload(pipeline):
    p = pipeline
    reviews = audit_reviews(P, p.row["candidate_id"])
    p.original["html"] = HTML + jsonld("U-850")
    result = p.upload()
    assert result["status"] == "needs_review"
    assert result["error_code"] == "model_mismatch"
    assert p.wiki.upload_count == 0
    assert recheck(p)["match_status"] == "rejected"
    assert recheck(p)["reason_code"]
    assert audit_reviews(P, p.row["candidate_id"]) == reviews
    assert stored(p)["sha256"] == p.row["sha256"]


def test_unchanged_product_evidence_uploads(pipeline):
    p = pipeline
    p.original["html"] = HTML + jsonld("U-750")
    assert p.upload()["status"] == "verified"
    assert recheck(p)["match_status"] == "verified"


def test_removed_model_link_is_held(pipeline):
    p = pipeline
    _grant_written_permission(p)
    p.original["html"] = f'<article><img src="{URL}"><p>Maker product photo</p></article>'
    result = p.upload()
    assert result["error_code"] == "product_match_unverified"
    assert recheck(p)["match_status"] == "needs_review"
    assert p.wiki.upload_count == 0


def test_image_removed_from_the_source_is_held(pipeline):
    p = pipeline
    _grant_written_permission(p)
    p.original["html"] = f'<article><img src="{OTHER}" alt="U-750"><p>U-750</p></article>'
    result = p.upload()
    assert result["error_code"] == "product_match_unverified"
    assert recheck(p)["reason_code"] == "image_not_on_source"
    assert p.wiki.upload_count == 0


def test_missing_source_page_is_held_as_a_lost_link(pipeline, monkeypatch):
    patch_photo_dependency(
        monkeypatch, "default_html_fetcher", lambda url: {"url": url, "status": 404, "text": ""}
    )
    assert pipeline.upload()["error_code"] == "product_match_unverified"
    assert pipeline.wiki.upload_count == 0


@pytest.mark.parametrize("outage", ["raise", 503])
def test_source_outage_blocks_without_declaring_a_mismatch(pipeline, monkeypatch, outage):
    p = pipeline
    p.wiki.mode = "lost_response"
    p.upload()
    healthy = photo_acquisition.default_html_fetcher

    def unavailable(url):
        if outage == "raise":
            raise ConnectionError("source down")
        return {"url": url, "status": outage, "text": ""}

    patch_photo_dependency(monkeypatch, "default_html_fetcher", unavailable)
    result = p.upload()
    assert result["error_code"] == "product_recheck_unavailable"
    assert recheck(p)["match_status"] == "unavailable"
    assert stored(p)["match_status"] == "verified"
    assert stored(p)["error_code"] == "upload_outcome_unknown"
    patch_photo_dependency(monkeypatch, "default_html_fetcher", healthy)
    assert p.upload()["status"] == "verified"
    assert p.wiki.upload_count == 1


def test_other_images_product_evidence_is_not_borrowed(pipeline):
    p = pipeline
    p.original["html"] = HTML + jsonld("U-850", OTHER)
    assert p.upload()["status"] == "verified"


def test_written_permission_does_not_skip_the_model_recheck(pipeline):
    p = pipeline
    _grant_written_permission(p)
    p.original["html"] = f'<article><img src="{URL}" alt="U-750"><p>U-750</p></article>'
    p.original["html"] += jsonld("U-850")
    assert p.upload()["error_code"] == "model_mismatch"
    assert p.wiki.upload_count == 0


def test_written_permission_needs_no_public_license_link(pipeline):
    p = pipeline
    p.original["html"] = f'<article><img src="{URL}" alt="U-750"><p>U-750 Photo</p></article>'
    _grant_written_permission(p)
    assert p.upload()["status"] == "verified"


def test_recovery_rechecks_the_model_before_repairing(pipeline):
    p = pipeline
    p.wiki.mode = "lost_response"
    p.upload()
    p.original["html"] = HTML + jsonld("U-850")
    writes = edit_count(p.wiki)
    assert p.upload()["error_code"] == "model_mismatch"
    assert p.wiki.upload_count == 1
    assert edit_count(p.wiki) == writes


def test_reflection_rechecks_the_model_immediately_before_the_write(pipeline, monkeypatch):
    p = pipeline
    name = p.upload()["filename"]
    apply_field = photo_photo_field.apply_photo_field

    def source_changes_during_apply(*args, **kwargs):
        p.original["html"] = HTML + jsonld("U-850")
        return apply_field(*args, **kwargs)

    patch_photo_dependency(monkeypatch, "apply_photo_field", source_changes_during_apply)
    assert p.apply(name)["results"][0]["hold_reason"] == "model_mismatch"
    assert p.wiki.write_count == 0
    assert p.wiki.text == TEXT


# ─── D: bytes and the file's public record are checked separately ────────────


def test_deleted_description_is_repaired_without_uploading(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.files[name]["description"] = ""
    result = p.upload()
    assert result["status"] == "verified"
    assert result["provenance_status"] == "written"
    assert "CC BY 4.0" in p.wiki.files[name]["description"]
    assert p.wiki.upload_count == 1


def test_other_editors_description_survives_the_repair(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.files[name]["description"] = "촬영 메모는 지우지 말 것"
    assert p.upload()["status"] == "verified"
    description = p.wiki.files[name]["description"]
    assert description.startswith("촬영 메모는 지우지 말 것")
    assert "CC BY 4.0" in description


def test_changed_license_record_requires_review(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    altered = p.wiki.files[name]["description"].replace("CC BY 4.0", "CC BY-NC 4.0")
    p.wiki.files[name]["description"] = altered
    result = p.upload()
    assert result["status"] == "failed"
    assert result["error_code"] == "provenance_review_required"
    assert p.wiki.files[name]["description"] == altered
    assert stored(p)["wiki_filename"] == name


def test_intact_description_needs_no_edit_even_on_a_later_date(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    writes = edit_count(p.wiki)
    p.wiki.files[name]["description"] = "\n".join(
        "* 확인일: 2020-01-01" if line.startswith("* 확인일:") else line
        for line in p.wiki.files[name]["description"].splitlines()
    )
    assert p.upload()["status"] == "verified"
    assert edit_count(p.wiki) == writes
    assert p.wiki.files[name]["description"].count("== 파일 정보 ==") == 1


@pytest.mark.parametrize("failure", ["wiki", "revision"])
def test_failed_description_repair_is_not_success(pipeline, monkeypatch, failure):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.files[name]["description"] = ""
    if failure == "wiki":
        p.wiki.mode = "provenance_failure"
    else:

        def conflict(*args, **kwargs):
            raise ValueError("편집 충돌")

        monkeypatch.setattr(uploads, "update_page", conflict)
    result = p.upload()
    assert result["status"] == "failed"
    assert result["error_code"] == "provenance_write_failed"
    assert p.wiki.upload_count == 1
    assert stored(p)["wiki_filename"] == name


def test_revocation_during_repair_blocks_the_description_write(pipeline, monkeypatch):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.files[name]["description"] = ""
    fetched = _deps_mcp_server_tools_images.candidate_payload

    def revoked_after_first_check(candidate):
        record_review(ADMIN, P, candidate["candidate_id"], decision="revoked", reason="Withdrawn")
        return fetched(candidate)

    patch_tool_dependency(monkeypatch, "candidate_payload", revoked_after_first_check)
    result = p.upload()
    assert result["error_code"] == "image_admin_approval_required"
    assert p.wiki.files[name]["description"] == ""


def test_repaired_written_permission_exposes_no_private_document(pipeline):
    p = pipeline
    _grant_written_permission(p)
    name = p.upload()["filename"]
    p.wiki.files[name]["description"] = ""
    assert p.upload()["status"] == "verified"
    description = p.wiki.files[name]["description"]
    assert "Written permission" in description
    assert "private:maker-letter-7" not in description


def test_reflection_repairs_a_deleted_description_first(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.files[name]["description"] = ""
    assert p.apply(name)["results"][0]["applied"]
    assert "CC BY 4.0" in p.wiki.files[name]["description"]
    assert p.wiki.upload_count == 1


def test_failed_description_repair_blocks_reflection(pipeline):
    p = pipeline
    name = p.upload()["filename"]
    p.wiki.files[name]["description"] = ""
    p.wiki.mode = "provenance_failure"
    assert p.apply(name)["results"][0]["hold_reason"] == "provenance_write_failed"
    assert p.wiki.write_count == 0
    assert p.wiki.text == TEXT


# ─── E: candidates and search progress commit together ───────────────────────

TWO_IMAGES = (
    f'<figure><img src="{URL}" alt="U-750"><p>U-750</p></figure>'
    '<figure><img src="https://cdn.example/second.png" alt="U-750"><p>U-750</p></figure>'
)


def image_fetcher(calls, stop_at=0):
    def download(url):
        calls.append(url)
        if len(calls) == stop_at:
            raise SystemExit("worker interrupted")
        content = png(640 + len(calls), 480)
        return content, {
            "status": "validated",
            "sha256": hashlib.sha256(content).hexdigest(),
            "width": 640,
            "height": 480,
        }

    return download


def acquire(p, fetch):
    return photo_acquisition.acquire(
        p.jid,
        [{"url": SOURCE, "kind": "official_page"}],
        fetcher=lambda url: {"url": url, "status": 200, "text": TWO_IMAGES},
        identity=IDENTITY,
        image_fetcher=fetch,
    )


def test_interrupted_search_keeps_the_candidate_and_its_progress(pipeline):
    p = pipeline
    with pytest.raises(SystemExit):
        acquire(p, image_fetcher([], stop_at=2))
    job = photo_views.public_job(p.jid)
    stage = job["search"]["stages"]["official_page"]
    assert len(job["candidates"]) == 1
    assert job["search"]["progress"] == "partial"
    assert "official_page" in job["search"]["pending_stages"]
    assert not stage["performed"]
    assert job["search"]["executed_urls"] == [SOURCE]
    assert stage["queries"][0]["candidate_count"] == 2
    assert stage["queries"][0]["validated_count"] == 1
    assert not stage["queries"][0]["finished"]


def test_interrupted_first_download_still_records_the_visited_page(pipeline):
    with pytest.raises(SystemExit):
        acquire(pipeline, image_fetcher([], stop_at=1))
    search = photo_views.public_job(pipeline.jid)["search"]
    assert search["progress"] == "partial"
    assert search["stages"]["official_page"]["queries"][0]["validated_count"] == 0


def test_finished_stage_reports_the_processed_candidates(pipeline):
    result = acquire(pipeline, image_fetcher([]))
    stage = result["search"]["stages"]["official_page"]
    assert stage["performed"]
    assert stage["queries"][0]["validated_count"] == 2
    assert stage["queries"][0]["finished"]


def test_request_budget_exhaustion_is_not_reported_as_complete(pipeline, monkeypatch):
    monkeypatch.setattr(settings, "PHOTO_ACQUIRE_MAX_REQUESTS", 2)
    result = acquire(pipeline, image_fetcher([]))
    stage = result["search"]["stages"]["official_page"]
    assert stage["limited"]
    assert stage["queries"][0]["validated_count"] == 1
    assert not result["search"]["complete"]
    assert "official_page" in result["search"]["pending_stages"]


def test_resumed_search_neither_duplicates_nor_loses_candidates(pipeline):
    p = pipeline
    reviews = audit_reviews(P, p.row["candidate_id"])
    with pytest.raises(SystemExit):
        acquire(p, image_fetcher([], stop_at=2))
    with connect() as conn:
        conn.execute("UPDATE image_jobs SET lock_json=? WHERE job_id=?", ('{"until": 1}', p.jid))
    result = acquire(p, image_fetcher([]))
    urls = [row["image_url"] for row in result["candidates"]]
    assert len(urls) == len(set(urls)) == 2
    assert [run["outcome"] for run in run_history(P, p.jid)][0] == "interrupted"
    assert audit_reviews(P, p.row["candidate_id"]) == reviews


def test_stale_worker_cannot_checkpoint_after_losing_its_lease(pipeline):
    p = pipeline

    def lose_lease(url):
        with connect() as conn:
            conn.execute("UPDATE image_jobs SET lock_json='{}' WHERE job_id=?", (p.jid,))
        return image_fetcher([])(url)

    with pytest.raises(ValueError, match="lease_lost"):
        acquire(p, lose_lease)
    assert not photo_views.public_job(p.jid)["candidates"]


# ─── F: receipt and candidate commit under one lease ─────────────────────────


def overtaken_by(p, prepare):
    """Expire the running request's lease and let a newer request finish inside it."""
    nested = []

    def takeover():
        p.wiki.after_upload = None
        set_lease(0)
        prepare()
        nested.append(p.upload())

    p.wiki.after_upload = takeover
    return nested


def test_late_success_cannot_overwrite_a_newer_failure(pipeline, monkeypatch):
    p = pipeline

    def unavailable(self, **kwargs):
        raise WikiUnavailableError("cannot reconcile")

    nested = overtaken_by(p, lambda: monkeypatch.setattr(WikiApi, "get", unavailable))
    with pytest.raises(ValueError, match="lease_lost"):
        p.upload()
    assert nested[0]["error_code"] == "upload_outcome_unknown"
    assert receipt()["result"]["error_code"] == "upload_outcome_unknown"
    assert stored(p)["status"] == "failed"
    assert stored(p)["error_code"] == "upload_outcome_unknown"


def test_late_failure_cannot_overwrite_a_newer_success(pipeline):
    p = pipeline
    nested = overtaken_by(p, lambda: None)
    p.wiki.mode = "lost_response"
    with pytest.raises(ValueError, match="lease_lost"):
        p.upload()
    assert nested[0]["status"] == "verified"
    assert receipt()["state"] == stored(p)["status"] == "verified"
    assert stored(p)["wiki_filename"] == nested[0]["filename"]


def test_active_lease_duplicate_changes_no_record(pipeline, monkeypatch):
    p = pipeline
    p.upload()
    set_lease(10**12)
    before = (stored(p), receipt())
    assert p.upload()["error_code"] == "image_upload_already_running"
    assert (stored(p), receipt()) == before
    monkeypatch.setattr(images, "fetch", lambda url, **kwargs: FetchResult(url, 404, {}, b""))
    p.upload()
    after = stored(p)
    assert (after["status"], after["error_code"]) == (before[0]["status"], before[0]["error_code"])
    assert after["wiki_filename"] == before[0]["wiki_filename"]
    assert after["uploaded_at"] == before[0]["uploaded_at"]


def test_expired_lease_owner_cannot_commit_any_state(pipeline):
    p = pipeline
    p.wiki.after_upload = lambda: set_lease(1)
    with pytest.raises(ValueError, match="lease_lost"):
        p.upload()
    assert receipt()["state"] == "pending"
    assert stored(p)["status"] == "validated"
    assert not stored(p)["wiki_filename"]


def test_receipt_and_candidate_agree_after_success(pipeline):
    p = pipeline
    uploaded = p.upload()
    assert receipt()["state"] == stored(p)["status"] == "verified"
    assert receipt()["lease_until"] == 0
    first = stored(p)
    assert p.upload()["filename"] == uploaded["filename"]
    assert stored(p)["uploaded_at"] == first["uploaded_at"]


def test_uploads_do_not_hold_sqlite_during_the_network_write(pipeline):
    import sqlite3

    p = pipeline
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

    p.wiki.after_upload = probe
    assert p.upload()["status"] == "verified"
    assert writable == [True]
