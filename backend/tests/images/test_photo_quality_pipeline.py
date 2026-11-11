"""Offline replay of the 32 reported products, plus real pipeline boundary checks.

URLs identify the observed incident. HTML and image responses below are controlled
reproductions, not cached vendor pages or a claim about current remote responses.
"""

import hashlib
import json
from html import escape
from pathlib import Path

import pytest

import app.images.acquisition as photo_acquisition
import app.images.candidates_store as candidate_store
import app.images.jobs as photo_jobs
import app.images.views as photo_views
from app.core.config import settings
from app.images import candidates as images
from app.integrations.http import FetchError, FetchResult
from app.storage.pipeline import connect
from tests.image_samples import gif, png
from tests.support.photo_dependencies import patch_photo_dependency

CASES = json.loads(
    (Path(__file__).parents[1] / "fixtures/photo_acquisition/observed_defects.json").read_text()
)["cases"]
GOOD = "https://cdn.example/exact.png"


def job(identity=None):
    identity = identity or {"model": "Unit 750", "model_number": "U-750"}
    with connect() as conn:
        jid = photo_jobs._insert_job(
            conn,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="page:1",
            product_id="psu:maker:unit750",
            title="Unit 750",
            page_id=1,
            review=0,
            created_at=1.0,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (json.dumps({"identity": identity, "candidates": []}), jid),
        )
    return jid


def run_html(html, monkeypatch, fetch, identity=None):
    identity = identity or {"model": "Unit 750", "model_number": "U-750"}
    monkeypatch.setattr(images, "fetch", fetch)
    return photo_acquisition.acquire(
        job(identity),
        [{"url": "https://maker.example/product", "kind": "official_page"}],
        fetcher=lambda url: {"url": url, "status": 200, "text": html},
        identity=identity,
    )


@pytest.mark.parametrize("case", CASES, ids=lambda row: row["product_id"])
def test_observed_defect_cannot_be_selected(case, monkeypatch):
    url, kind = case["image_url"], case["defect"]
    body = (
        gif(1, 1)
        if kind == "tracking_pixel"
        else gif(82, 22)
        if kind == "status_icon"
        else png(640, 480)
    )
    status = 404 if kind == "http_not_found" else 200
    html = f'<article><img src="{escape(url)}"><p>{escape(case["caption"])}</p></article>'
    identity = {"model": case["title"], "manufacturer": case["title"].split()[0]}
    result = run_html(
        html, monkeypatch, lambda address, **kw: FetchResult(address, status, {}, body), identity
    )
    assert result["selected"] is None
    assert not result["wiki_filename"]
    if kind == "missing_url":
        assert result["candidates"] == []
    else:
        candidate = result["candidates"][0]
        if kind == "model_mismatch":
            assert candidate["match_status"] == "rejected"
        else:
            expected = {
                "tracking_pixel": "placeholder_image",
                "status_icon": "low_resolution",
                "http_not_found": "http_not_found",
            }[kind]
            assert candidate["file_validation"]["result"] == expected
            assert candidate["file_status"] != "ready"


def licensed_image(url=GOOD):
    return (
        f'<article><img data-src="{url}" alt="U-750"><p>U-750 Photo by Maker</p>'
        '<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>'
    )


def test_first_pixel_is_retained_as_invalid_and_later_product_is_selected(monkeypatch):
    def fetch(url, **kw):
        content = gif() if url.endswith("/first.gif") else png(640, 480)
        return FetchResult(url, 200, {}, content)

    html = '<img src="/first.gif">' + licensed_image() + '<img src="/last.gif">'
    result = run_html(html, monkeypatch, fetch)
    assert len(result["candidates"]) == 3
    assert result["selected"]["image_url"] == GOOD
    assert result["file_status"] == "ready"
    assert result["selected"]["sha256"] == hashlib.sha256(png(640, 480)).hexdigest()


def test_low_resolution_is_preserved_but_not_selected(monkeypatch):
    result = run_html(
        licensed_image(), monkeypatch, lambda url, **kw: FetchResult(url, 200, {}, png(300, 200))
    )
    candidate = result["candidates"][0]
    assert candidate["file_validation"]["result"] == "low_resolution"
    assert candidate["sha256"]
    assert result["selected"] is None


def test_quality_budget_is_partial_and_does_not_fetch_beyond_limit(monkeypatch):
    monkeypatch.setattr(settings, "PHOTO_MAX_CANDIDATES", 1)
    seen = []

    def fetch(url, **kw):
        seen.append(url)
        return FetchResult(url, 200, {}, png(640, 480))

    result = run_html(licensed_image() + '<img src="/other.png">', monkeypatch, fetch)
    assert len(seen) == 1
    assert result["search"]["progress"] == "partial"
    assert result["search"]["limited"] is True


def test_mime_and_redirect_evidence(monkeypatch):
    def fetch(url, **kw):
        return FetchResult(
            "https://cdn.example/original.png",
            200,
            {"content-type": "image/png"},
            png(640, 480),
            [{"url": url, "status": 302, "target": "https://cdn.example/original.png"}],
        )

    monkeypatch.setattr(images, "fetch", fetch)
    content, check = images.fetch_external_image(GOOD)
    assert content
    assert check["file_validation"]["final_url"].endswith("/original.png")
    assert check["file_validation"]["redirects"][0]["status"] == 302
    monkeypatch.setattr(
        images,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "text/html"}, png(640, 480)),
    )
    content, check = images.fetch_external_image(GOOD)
    assert content is None
    assert check["file_validation"]["result"] == "invalid_format"
    assert check["error_code"] == "invalid_image"


@pytest.mark.parametrize(
    "url", ["", "data:image/gif;base64,abcd", "https://user:pass@cdn.example/a.png"]
)
def test_invalid_url_never_downloads(url, monkeypatch):
    monkeypatch.setattr(images, "fetch", lambda *a, **k: pytest.fail("unexpected download"))
    content, check = images.fetch_external_image(url)
    assert content is None
    assert check["file_validation"]["result"] == "download_failed"


def test_http_failure_codes_remain_compatible(monkeypatch):
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 404))
    _, check = images.fetch_external_image(GOOD)
    assert check["error_code"] == "source_blocked"
    assert check["file_validation"]["result"] == "http_not_found"

    def timeout(*a, **kw):
        raise FetchError("FETCH_TIMEOUT", "timeout")

    monkeypatch.setattr(images, "fetch", timeout)
    _, check = images.fetch_external_image(GOOD)
    assert check["error_code"] == "download_timeout"
    assert check["file_validation"]["result"] == "download_failed"


def test_changed_bytes_are_distinct_from_invalid_format(monkeypatch):
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    payload, check = images.candidate_payload({"image_url": GOOD, "sha256": "a" * 64})
    assert payload is None
    assert check["error_code"] == "invalid_image"
    assert check["file_validation"]["result"] == "image_changed"


def test_upload_rechecks_quality_even_when_old_candidate_is_validated(monkeypatch):
    body = png(100, 100)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, body))
    payload, check = images.candidate_payload(
        {"image_url": GOOD, "sha256": hashlib.sha256(body).hexdigest(), "status": "validated"}
    )
    assert payload is None
    assert check["file_validation"]["result"] == "low_resolution"


def test_candidate_registration_persists_quality_result(monkeypatch):
    body = png(100, 100)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, body))
    monkeypatch.setattr(
        images,
        "assess_rights",
        lambda record: {"rights_status": "needs_review", "rights_evidence": ""},
    )
    row = images.register_external_candidate(
        "alice",
        product_id="psu:maker:unit750",
        source_page_url="https://maker.example/product",
        image_url=GOOD,
        match_evidence="U-750",
        rights_holder="Maker",
        reuse_basis="unknown",
        account_id="a",
        wiki_id="w",
    )
    assert row["status"] == "quality_review_required"
    saved = candidate_store.get_image_candidate(row["candidate_id"], "alice")
    assert json.loads(saved["file_validation_json"])["result"] == "low_resolution"
    assert candidate_store.get_image_candidate(row["candidate_id"], "bob") is None


def test_registration_does_not_borrow_match_from_other_image(monkeypatch):
    jid = job()
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    patch_photo_dependency(
        monkeypatch,
        "default_html_fetcher",
        lambda url: {"url": url, "status": 200, "text": licensed_image()},
    )
    monkeypatch.setattr(
        images,
        "assess_rights",
        lambda record: {"rights_status": "needs_review", "rights_evidence": ""},
    )
    row = images.register_external_candidate(
        "alice",
        product_id="psu:maker:unit750",
        source_page_url="https://maker.example/product",
        image_url="https://cdn.example/unrelated.png",
        match_evidence="U-750",
        rights_holder="Maker",
        reuse_basis="unknown",
        acquisition_job_id=jid,
        account_id="a",
        wiki_id="w",
    )
    assert row["match_status"] == "needs_review"


def test_corrupt_file_cannot_reach_rights_assessment(monkeypatch):
    monkeypatch.setattr(
        images,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {}, b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"),
    )
    monkeypatch.setattr(
        images, "assess_rights", lambda record: pytest.fail("corrupt image evaluated for rights")
    )
    row = images.register_external_candidate(
        "alice",
        product_id="psu:x",
        source_page_url="https://maker.example/product",
        image_url="https://cdn.example/image.gif",
        match_evidence="U-750",
        rights_holder="Maker",
        reuse_basis="unknown",
    )
    assert row["status"] == "failed"
    assert row["file_validation"]["result"] == "file_corrupted"


def test_changed_and_low_resolution_bytes_report_change_first(monkeypatch):
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(100, 100)))
    payload, check = images.candidate_payload({"image_url": GOOD, "sha256": "a" * 64})
    assert payload is None
    assert check["file_validation"]["result"] == "image_changed"
    assert "low_resolution" in check["file_validation"]["warnings"]


def test_acquisition_does_not_replace_a_selected_image_after_bytes_change(monkeypatch):
    body = [png(640, 480)]
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, body[0]))
    identity = {"model": "Unit 750", "model_number": "U-750"}
    jid = job(identity)

    def acquire():
        return photo_acquisition.acquire(
            jid,
            [{"url": "https://maker.example/product", "kind": "official_page"}],
            fetcher=lambda url: {"url": url, "status": 200, "text": licensed_image()},
            identity=identity,
        )

    assert acquire()["selected"]
    body[0] = png(641, 480)
    result = acquire()
    assert result["selected"] is None
    assert result["candidates"][0]["file_validation"]["result"] == "image_changed"
    assert acquire()["selected"] is None
    with connect() as conn:
        assert (
            conn.execute("SELECT count(*) FROM image_events WHERE kind='image_changed'").fetchone()[
                0
            ]
            == 1
        )


def test_small_status_icon_cannot_pass_with_valid_model_and_license(monkeypatch):
    # The previous width-only cutoff was 80px, so a genuine 82x22 GIF passed.
    result = run_html(
        licensed_image("https://cdn.example/status02.gif"),
        monkeypatch,
        lambda url, **kw: FetchResult(url, 200, {}, gif(82, 22)),
    )
    assert result["selected"] is None
    assert result["candidates"][0]["file_validation"]["result"] == "low_resolution"


def test_a_new_empty_source_does_not_revoke_a_verified_selection(monkeypatch):
    identity = {"model": "Unit 750", "model_number": "U-750"}
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    jid = job(identity)
    before = photo_acquisition.acquire(
        jid,
        [{"url": "https://maker.example/product"}],
        fetcher=lambda url: {"text": licensed_image()},
        identity=identity,
    )
    assert before["selected"]
    after = photo_acquisition.acquire(
        jid,
        [{"url": "https://maker.example/empty"}],
        fetcher=lambda url: {"text": "<p>No image found</p>"},
        identity=identity,
    )
    assert after["selected"] == before["selected"]
    assert after["rights_status"] == "verified"


def test_404_is_not_downloaded_again_until_the_configured_recheck(monkeypatch):
    count = {"downloads": 0}

    def fetch(url, **kwargs):
        count["downloads"] += 1
        return FetchResult(url, 404, {}, b"")

    monkeypatch.setattr(images, "fetch", fetch)
    jid = job()
    for _ in range(2):
        photo_acquisition.acquire(
            jid,
            [{"url": "https://maker.example/a"}],
            fetcher=lambda url: {"text": licensed_image()},
            identity={"model_number": "U-750"},
        )
    assert count["downloads"] == 1
    assert photo_views.public_job(jid)["candidates"][0]["file_validation"]["cached_failure"]


def test_same_photo_across_models_is_reviewed_without_cross_account_disclosure(monkeypatch):
    first = job()
    photo_acquisition.acquire(
        first,
        [{"url": "https://maker.example/a"}],
        fetcher=lambda url: {"text": licensed_image()},
        identity={"model_number": "U-750"},
        image_fetcher=lambda url: (b"image", {"status": "validated", "sha256": "c" * 64}),
    )
    with connect() as conn:
        second = photo_jobs._insert_job(
            conn,
            account_id="a",
            wiki_id="w",
            owner="alice",
            key="page:2",
            product_id="psu:maker:unit850",
            title="Unit 850",
            page_id=2,
            review=0,
            created_at=1,
        )
    result = photo_acquisition.acquire(
        second,
        [{"url": "https://maker.example/b"}],
        fetcher=lambda url: {"text": licensed_image().replace("U-750", "U-850")},
        identity={"model_number": "U-850"},
        image_fetcher=lambda url: (b"image", {"status": "validated", "sha256": "c" * 64}),
    )
    assert result["selected"] is None
    assert result["candidates"][0]["product_match"]["reason_code"] == "shared_photo_requires_review"
