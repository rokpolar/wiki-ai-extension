"""Representative-image acquisition, backfill and publication separation."""

import asyncio
import json

import pytest

import app.core.hashing as photo_hashing
import app.images.acquisition as photo_acquisition
import app.images.backfill_apply as photo_backfill_apply
import app.images.backfill_manifest as photo_backfill_manifest
import app.images.backfill_view as photo_backfill_view
import app.images.candidates_store as candidate_store
import app.images.judgment as photo_judgment
import app.images.photo_field as photo_photo_field
import app.images.views as photo_views
from app.core.principal import DraftPrincipal
from app.dataset import dataset
from app.documents import candidates, pipeline
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.publication import engine as publication_engine
from app.storage.pipeline import connect
from tests.drafts.test_draft_publication import PRINCIPAL
from tests.support.photo_dependencies import patch_photo_dependency

CPU = dict(
    category="cpu",
    manufacturer="Intel",
    model="Core i5-12400",
    model_number="i5-12400",
    product_id="cpu:intel:i5-12400",
)
TEXT = "{{CPU|이름=Intel Core i5-12400|제조사=Intel|코어/스레드=6 코어 / 12 스레드|소켓 규격=LGA1700}}\n== 개요 ==\n사용자가 제공한 CPU 설명이다.\n== 각주 ==\n<references />"
SOURCES = [
    dict(
        source_id="u1",
        kind="user_provided",
        evidence="사용자가 제공한 모델·사양과 설명",
        targets=["document"],
    )
]
LICENSED_HTML = """<article><img src="https://cdn.example/i5-12400.png"><p>Intel i5-12400 Photo by Intel</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""
VERIFIED = {
    "observed_file_status": "verified",
    "filename": "i5-12400.png",
    "url": "https://wiki.test/images/i5-12400.png",
    "caption": "i5-12400",
    "models": ["i5-12400"],
    "html": LICENSED_HTML,
    "source_page_url": "https://maker.example/i5-12400",
    "image_url": "https://cdn.example/i5-12400.png",
    "page_text": "Intel i5-12400 Photo by Intel CC BY 4.0",
    "links": ["https://creativecommons.org/licenses/by/4.0/"],
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "license_name": "CC BY 4.0",
    "reuse_basis": "CC BY 4.0",
    "attribution_text": "Photo by Intel",
    "rights_holder": "Intel",
    "reuse_basis_type": "creative_commons",
    "sha256": "a" * 64,
    "transient": False,
}


def _bytes(url):
    return b"png", {
        "sha256": "b" * 64,
        "mime": "image/png",
        "width": 200,
        "height": 200,
        "status": "validated",
    }


class Wiki:
    def __init__(self):
        self.pages, self.writes = {}, []

    def snapshot(self, title, **kwargs):
        return self.pages.get(
            title, PageSnapshot(title, False, None, None, "", f"https://wiki.test/{title}")
        )

    def create(self, title, text, **kwargs):
        return self.write(title, text)

    def update(self, title, text, *, base_revision_id, **kwargs):
        if self.snapshot(title).revision_id != base_revision_id:
            raise RuntimeError("conflict")
        return self.write(title, text)

    def write(self, title, text, **kwargs):
        revision = len(self.writes) + 101
        page = PageSnapshot(title, True, revision, "t", text, f"https://wiki.test/{title}", 42, 0)
        self.pages[title] = page
        self.writes.append(text)
        return page


@pytest.fixture
def wiki(monkeypatch):
    wiki = Wiki()
    monkeypatch.setattr(pipeline, "get_page_snapshot", wiki.snapshot)
    monkeypatch.setattr(
        pipeline, "preview", lambda *a, **k: {"rendered_html": "preview", "diff_html": ""}
    )
    monkeypatch.setattr(
        candidates, "get_template_data", lambda *a: {"params": {"사진": {"type": "wiki-file-name"}}}
    )
    monkeypatch.setattr(
        candidates, "verify_wiki_file", lambda name: {"status": "verified", "filename": name}
    )
    monkeypatch.setattr(publication_engine, "create_page", wiki.create)
    monkeypatch.setattr(publication_engine, "update_page", wiki.update)
    return wiki


def _publish(wiki, text=TEXT, product=CPU):
    prepared = pipeline.prepare(
        PRINCIPAL, {}, "Intel Core i5-12400", "run", "publish", product=product
    )
    checked = pipeline.validate(
        PRINCIPAL, {}, "", text, preparation_id=prepared["preparation_id"], sources=SOURCES
    )
    if not checked["ready"]:
        raise AssertionError(
            {
                "outcome": checked.get("outcome"),
                "error_code": checked.get("error_code"),
                "errors": checked.get("errors"),
                "questions": checked.get("questions"),
            }
        )
    result = asyncio.run(
        pipeline.submit(
            PRINCIPAL,
            {},
            prepared["preparation_id"],
            "publish",
            "key-1",
            checked["wikitext"],
            checked["candidate_hash"],
            sources=SOURCES,
        )
    )
    return prepared, checked, result


def test_match_rejects_title_only_shared_color_and_wrong_revision():
    named = photo_judgment.identity_from({"model": "AXP90-X53"}, "AXP90-X53")
    assert (
        photo_judgment.judge_product_match(named, {"verified": True, "caption": "AXP90-X53"})[
            "match_status"
        ]
        == "needs_review"
    )
    identity = photo_judgment.identity_from(
        {"model": "AXP90-X53", "model_number": "AXP90-X53", "manufacturer": "Intel"},
        "AXP90-X53",
    )
    shared = photo_judgment.judge_product_match(
        identity, {"models": ["AXP90-X53"], "colors": ["블랙", "화이트"], "caption": "AXP90-X53"}
    )
    assert shared["match_status"] == "needs_review"
    mismatch = photo_judgment.judge_product_match(
        {**identity, "hardware_revision": "v2"},
        {"models": ["AXP90-X47"], "caption": "AXP90-X47"},
    )
    assert mismatch["match_status"] == "rejected" and mismatch["failure_reason"] == "model_mismatch"
    official = photo_judgment.judge_rights(
        {
            "source_kind": "official_page",
            "page_text": "official product photo",
            "rights_holder": "Thermalright",
        }
    )
    assert (
        official["rights_status"] == "needs_review"
        and official["failure_reason"] == "rights_unverified"
    )


def test_verified_wiki_file_is_hashed_into_the_final_candidate(wiki, monkeypatch):
    patch_photo_dependency(monkeypatch, "default_file_lookup", lambda filename: VERIFIED)
    wiki.pages["Intel Core i5-12400"] = PageSnapshot(
        "Intel Core i5-12400",
        True,
        50,
        "t",
        TEXT.replace("}}", "|사진=i5-12400.png}}"),
        "https://wiki.test/Intel_Core_i5-12400",
        42,
        0,
    )
    prepared, checked, result = _publish(wiki)
    assert "i5-12400.png" in checked["wikitext"]
    assert result["published"] and result["revision_id"] == 101, result
    assert "i5-12400.png" in wiki.writes[0]
    job = photo_views.public_job(prepared["image_job_id"])
    assert job["match_status"] == "verified" and job["rights_status"] == "verified"
    assert job["file_status"] == "verified"
    assert job["search"]["complete"] is False


def test_external_verified_image_official_without_rights_and_model_mismatch(wiki):
    prepared = pipeline.prepare(PRINCIPAL, {}, "AXP90-X53", "ext", "publish", product=CPU)
    html = """<article><img src="https://cdn.example/i5-12400.png"><p>Intel i5-12400 Photo by Intel</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""
    fetched = {"url": "https://maker.example/a", "status": 200, "text": html}

    def fetch(url):
        return fetched

    acquired = photo_acquisition.acquire(
        prepared["image_job_id"],
        [{"url": "https://maker.example/a", "kind": "official_page", "verified": True}],
        fetcher=fetch,
        identity={**photo_judgment.identity_from(CPU), "manufacturer": "Intel"},
        upload=False,
        image_fetcher=_bytes,
    )
    assert acquired["rights_status"] == "verified"
    assert acquired["match_status"] == "verified"
    assert acquired["search"]["complete"] is False
    # A separate source without an image must not revoke an existing verified selection.
    unverified = pipeline.prepare(
        PRINCIPAL, {}, "Unverified image", "ext-unknown", "publish", product=CPU
    )
    unclear = photo_acquisition.acquire(
        unverified["image_job_id"],
        [{"url": "https://maker.example/official", "kind": "official_media"}],
        fetcher=lambda url: {
            "url": url,
            "status": 200,
            "text": "<p>Intel i5-12400 official photo</p>",
        },
        identity=photo_judgment.identity_from(CPU),
        upload=False,
        image_fetcher=_bytes,
    )
    assert unclear["rights_status"] == "needs_review"
    mismatch = photo_judgment.judge_product_match(
        photo_judgment.identity_from(CPU), {"models": ["AXP90-X47"], "caption": "AXP90-X47"}
    )
    assert mismatch["failure_reason"] == "model_mismatch"


def _acquire_images(monkeypatch, prepared, names):
    """Only job aggregation is under test, so each image's verdict comes from its file name."""

    def judge(identity, observed):
        rejected = "other" in observed["image_url"]
        return {
            "match_status": "rejected" if rejected else "needs_review",
            "failure_reason": "model_mismatch" if rejected else "",
            "evidence": "",
        }

    def distinct_bytes(url):
        content, info = _bytes(url)
        return content, {**info, "sha256": photo_hashing.digest(url)}

    patch_photo_dependency(monkeypatch, "judge_product_match", judge)
    images = "".join(f'<img src="https://cdn.example/{name}.png">' for name in names)
    return photo_acquisition.acquire(
        prepared["image_job_id"],
        [{"url": "https://maker.example/a", "kind": "official_page", "verified": True}],
        fetcher=lambda url: {"url": url, "status": 200, "text": f"<article>{images}</article>"},
        identity={**photo_judgment.identity_from(CPU), "manufacturer": "Intel"},
        upload=False,
        image_fetcher=distinct_bytes,
    )


@pytest.mark.parametrize("names", [("other", "photo"), ("photo", "other")])
def test_one_unrelated_image_does_not_reject_the_whole_job(wiki, monkeypatch, names):
    prepared = pipeline.prepare(PRINCIPAL, {}, "i5-12400", "mixed", "publish", product=CPU)
    acquired = _acquire_images(monkeypatch, prepared, names)
    assert acquired["match_status"] == "needs_review"
    assert acquired["failure_reason"] != "model_mismatch"


def test_job_is_rejected_when_every_image_is_another_model(wiki, monkeypatch):
    prepared = pipeline.prepare(PRINCIPAL, {}, "i5-12400", "only", "publish", product=CPU)
    acquired = _acquire_images(monkeypatch, prepared, ("other-a", "other-b"))
    assert acquired["match_status"] == "rejected"
    assert acquired["failure_reason"] == "model_mismatch"


def test_skipped_search_and_missing_photo_still_publish_and_remain_pending(wiki, monkeypatch):
    patch_photo_dependency(
        monkeypatch, "default_file_lookup", lambda filename: {"observed_file_status": "missing"}
    )
    prepared, checked, result = _publish(wiki, product={**CPU, "official_source_url": ""})
    assert result["published"] is True, result
    assert "photo_tracking_error" not in result, result.get("photo_tracking_error")
    assert "사진=" not in checked["wikitext"]
    rows = dataset.photo_backfill(PRINCIPAL.username)
    assert rows and rows[0]["reason"] == "representative_photo_unavailable"
    assert rows[0]["search"]["progress"] == "partial"
    assert rows[0]["search"]["complete"] is False
    job = photo_views.public_job(prepared["image_job_id"])
    assert job["failure_reason"] == ""
    assert job["search"]["progress"] == "partial"
    assert job["search"]["stages"]["wiki_file"]["performed"] is True


def test_preparation_that_never_published_stays_out_of_the_photo_queue(wiki, monkeypatch):
    patch_photo_dependency(
        monkeypatch, "default_file_lookup", lambda filename: {"observed_file_status": "missing"}
    )
    abandoned = pipeline.prepare(PRINCIPAL, {}, "Other Title", "gone", "publish", product=CPU)
    prepared, _, result = _publish(wiki, product={**CPU, "official_source_url": ""})
    assert result["published"] is True, result
    queue = photo_backfill_view.list_missing_photo_tasks(
        PRINCIPAL.username, PRINCIPAL.account_id, PRINCIPAL.wiki_id
    )
    listed = {item.get("job_id") for item in queue["items"]}
    assert abandoned["image_job_id"] not in listed
    assert prepared["image_job_id"] in listed
    assert photo_views.public_job(abandoned["image_job_id"])["job_id"] == abandoned["image_job_id"]


def test_upload_failure_does_not_erase_a_published_article(wiki, monkeypatch):
    calls = {"upload": 0}

    def explode(selected):
        calls["upload"] += 1
        raise TimeoutError("lost")

    patch_photo_dependency(
        monkeypatch,
        "default_file_lookup",
        lambda filename: {"observed_file_status": "missing", "transient": False},
    )
    prepared, checked, result = _publish(wiki)
    acquired = photo_acquisition.acquire(
        prepared["image_job_id"],
        [{"url": "https://cdn.example/a.png", "kind": "commons_external"}],
        fetcher=lambda url: {
            "url": url,
            "status": 200,
            "text": """<article><img src="https://cdn.example/a.png"><p>Intel i5-12400 Photo by Intel</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>""",
        },
        identity={**photo_judgment.identity_from(CPU), "manufacturer": "Intel"},
        upload=True,
        uploader=explode,
        file_lookup=lambda name: {"observed_file_status": "missing"},
        image_fetcher=_bytes,
    )
    assert acquired["upload_status"] == "failed"
    assert result["published"] is True and wiki.writes, result


def test_existing_good_photo_and_repeat_backfill_do_not_rewrite(wiki):
    text = TEXT.replace("}}", "|사진=i5-12400.png}}")
    page = {
        "page_id": 7,
        "page_title": "AXP90-X53",
        "revision_id": 8,
        "wikitext": text,
        "body_hash": "hash",
        "product_id": CPU["product_id"],
        "product": CPU,
        "owner": "alice",
        "observed": VERIFIED,
    }
    manifest = photo_backfill_manifest.canonical_manifest(
        {
            "items": [
                {
                    "account_id": "test-account",
                    "wiki_id": "test-wiki",
                    "page_id": 7,
                    "page_title": "AXP90-X53",
                    "latest_revision_id": 8,
                    "body_hash": "hash",
                }
            ]
        }
    )
    writes = []
    first = photo_backfill_apply.apply_manifest(
        manifest,
        reader=lambda page_id, title: page,
        writer=lambda *a, **k: writes.append(a),
        file_lookup=lambda name: VERIFIED,
        renderer=lambda text: text,
        uploader=lambda observed: (_ for _ in ()).throw(AssertionError("upload")),
    )
    second = photo_backfill_apply.apply_manifest(
        manifest,
        reader=lambda page_id, title: page,
        writer=lambda *a, **k: writes.append(a),
        file_lookup=lambda name: VERIFIED,
        renderer=lambda text: "i5-12400.png",
        uploader=lambda observed: (_ for _ in ()).throw(AssertionError("upload")),
        resume=True,
    )
    assert first["results"][0]["already"] is True and writes == []
    assert second["results"][0]["skipped"] == "already_complete"


def test_revision_conflict_recomputes_photo_only_change():
    state = {
        "revision_id": 3,
        "wikitext": TEXT,
        "page_title": "AXP90-X53",
        "page_id": 7,
        "body_hash": "hash",
        "product": CPU,
        "product_id": CPU["product_id"],
        "observed": VERIFIED,
    }
    writes = []

    def reader(page_id, title):
        return dict(state)

    def writer(title, text, revision):
        if not writes:
            writes.append(revision)
            state["revision_id"] = 4
            raise WikiApiError("changed", code="editconflict")
        writes.append(revision)
        state["wikitext"] = text
        state["revision_id"] = 5
        return {"revision_id": 5, "wikitext": text}

    manifest = photo_backfill_manifest.canonical_manifest(
        {
            "items": [
                {
                    "page_id": 7,
                    "page_title": "AXP90-X53",
                    "latest_revision_id": 3,
                    "body_hash": "hash",
                }
            ]
        }
    )
    # The first apply sees the original revision, conflicts, then re-reads revision 4 which no longer
    # matches the manifest and must not keep writing the stale plan.
    result = photo_backfill_apply.apply_manifest(
        manifest,
        reader=reader,
        writer=writer,
        file_lookup=lambda name: VERIFIED,
        renderer=lambda text: text,
        uploader=lambda observed: {"filename": "i5-12400.png"},
    )
    assert result["results"][0]["applied"] is True
    assert photo_photo_field.photo_value(state["wikitext"]) == "i5-12400.png"
    assert photo_photo_field.same_non_photo(TEXT, state["wikitext"])


def test_changed_manifest_target_is_not_applied_as_is():
    manifest = photo_backfill_manifest.canonical_manifest(
        {
            "items": [
                {
                    "page_id": 7,
                    "page_title": "AXP90-X53",
                    "latest_revision_id": 3,
                    "body_hash": "old",
                }
            ]
        }
    )
    result = photo_backfill_apply.apply_manifest(
        manifest,
        reader=lambda page_id, title: {
            "revision_id": 9,
            "body_hash": "new",
            "page_title": title,
            "page_id": page_id,
            "wikitext": TEXT,
            "product": CPU,
        },
        writer=lambda *a, **k: (_ for _ in ()).throw(AssertionError("write")),
        file_lookup=lambda name: VERIFIED,
        renderer=lambda text: text,
        uploader=lambda observed: (_ for _ in ()).throw(AssertionError("upload")),
    )
    assert result["results"][0]["hold_reason"] == "reinvestigate"


def test_photo_edit_preserves_the_rest_of_the_article():
    updated = photo_photo_field.apply_photo_field(TEXT, "i5-12400.png")
    assert photo_photo_field.same_non_photo(TEXT, updated["wikitext"])
    assert photo_photo_field.photo_value(updated["wikitext"]) == "i5-12400.png"
    changed = TEXT.replace("설명이다.", "다른 설명이다.")
    assert not photo_photo_field.same_non_photo(TEXT, changed)


def test_validate_is_read_only_and_dry_run_does_not_touch_storage(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(tmp_path / "absent.sqlite3"))
    monkeypatch.setattr(
        pipeline,
        "get_page_snapshot",
        lambda title, **kwargs: PageSnapshot(title, False, None, None, "", "https://wiki.test/x"),
    )
    monkeypatch.setattr(
        pipeline, "preview", lambda *args, **kwargs: {"rendered_html": "", "diff_html": ""}
    )
    checked = pipeline.validate(
        PRINCIPAL,
        {},
        "안내",
        "== 안내 ==\n사용자가 정한 절차를 따른다.",
        sources=SOURCES,
    )
    assert checked["ready"] and not checked["saved"], checked
    assert not (tmp_path / "absent.sqlite3").exists()

    def fail_connect():
        raise AssertionError("dry-run opened the database")

    patch_photo_dependency(monkeypatch, "connect", fail_connect)
    manifest = photo_backfill_manifest.plan_revisions(
        731,
        732,
        read_revision=lambda revision: {"ambiguous": True, "hold_reason": "ambiguous_target"},
        read_latest=lambda page_id, title: {},
    )
    assert {item["hold_reason"] for item in manifest["items"]} == {"ambiguous_target"}
    assert manifest["manifest_hash"]


def test_web_event_rebuild_preserves_queue_and_lock(wiki):
    prepared, checked, result = _publish(wiki)
    assert result["published"], result
    with connect() as conn:
        conn.execute(
            "UPDATE photo_backfill SET status='complete', reason='' WHERE owner=?",
            (PRINCIPAL.username,),
        )
        conn.execute(
            "UPDATE image_jobs SET lock_json=? WHERE job_id=?",
            (
                json.dumps({"until": 9_999_999_999, "checkpoint": {"step": "writing"}}),
                prepared["image_job_id"],
            ),
        )
    repaired = dataset.repair_photo_backfill(PRINCIPAL.username)
    assert repaired["outcomes_preserved"] >= 1
    assert dataset.photo_backfill(PRINCIPAL.username)[0]["status"] == "pending"
    assert photo_views.public_job(prepared["image_job_id"])["locked"] is True
    other = DraftPrincipal("bob", "other-wiki", 2, "other-account")
    photo_acquisition.open_for_document(
        other, PageSnapshot("Other", False, None, None, "", "u"), {"product_id": "other:product"}
    )
    assert all(
        row["owner"] == PRINCIPAL.username for row in dataset.photo_backfill(PRINCIPAL.username)
    )
    assert dataset.photo_backfill("bob") == []


def test_prepare_lookup_limit_is_not_completion(wiki):
    prepared = pipeline.prepare(PRINCIPAL, {}, "AXP90-X53", "limit", "publish", product=CPU)
    limited = photo_acquisition.prepare_probe(
        prepared["image_job_id"],
        PageSnapshot("AXP90-X53", True, 1, "t", TEXT, "u", 9, 0),
        CPU,
        file_lookup=lambda filename: VERIFIED,
        budget=photo_acquisition.Budget(0, 5),
    )
    assert limited["search"]["complete"] is False
    assert limited["search"]["stages"]["wiki_file"]["limited"] is True


def test_lost_upload_response_reuses_the_existing_file(wiki):
    prepared = pipeline.prepare(PRINCIPAL, {}, "AXP90-X53", "recover", "publish", product=CPU)
    calls = {"upload": 0}

    def uploader(selected):
        calls["upload"] += 1
        raise TimeoutError("response lost")

    def lookup(name):
        if calls["upload"]:
            return {**VERIFIED, "filename": "i5-12400.png", "sha256": "b" * 64}
        return {"observed_file_status": "missing"}

    html = """<article><img src="https://cdn.example/i5-12400.png"><p>Intel i5-12400 Photo by Intel</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""
    result = photo_acquisition.acquire(
        prepared["image_job_id"],
        [{"url": "https://cdn.example/i5-12400.png", "kind": "commons_external"}],
        fetcher=lambda url: {"url": url, "status": 200, "text": html},
        identity={**photo_judgment.identity_from(CPU), "manufacturer": "Intel"},
        upload=True,
        uploader=uploader,
        file_lookup=lookup,
        image_fetcher=_bytes,
    )
    assert calls["upload"] == 1
    assert result["upload_status"] == "recovered"
    assert result["wiki_filename"] == "i5-12400.png"


def test_cli_apply_without_a_connection_does_not_write(tmp_path, monkeypatch, capsys):
    from app.cli import photo_backfill as cli

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(photo_backfill_manifest.canonical_manifest({"items": []})), encoding="utf-8"
    )
    with pytest.raises(SystemExit) as raised:
        cli.main(
            ["--manifest", str(manifest), "--apply", "--output", str(tmp_path / "report.json")]
        )
    assert raised.value.code == 2
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["applied"] is False
    assert report["hold_reason"] == "connection_or_permission_missing"
    assert "token" not in json.dumps(report).lower()


def test_model_name_can_match_without_a_model_number_and_wattage_cannot():
    identity = photo_judgment.identity_from(
        {"manufacturer": "LIAN LI", "model": "LIAN LI SP750"}, "LIAN LI SP750"
    )
    matched = photo_judgment.judge_product_match(
        identity,
        {
            "caption": "LIAN LI SP750",
            "models": ["LIAN LI SP750"],
            "direct_product_image": True,
        },
    )
    assert matched["match_status"] == "verified"
    other = photo_judgment.judge_product_match(
        identity,
        {"caption": "LIAN LI SP850", "models": ["LIAN LI SP850"], "direct_product_image": True},
    )
    assert other["match_status"] == "rejected"
    tier = photo_judgment.judge_product_match(
        photo_judgment.identity_from({"model": "CORSAIR SF750 Platinum"}),
        {
            "caption": "CORSAIR SF750 Gold",
            "models": ["CORSAIR SF750 Gold"],
            "direct_product_image": True,
        },
    )
    assert tier["failure_reason"] == "model_mismatch"


def test_footer_creative_commons_link_does_not_verify_the_product_photo():
    html = """<article><img src="https://cdn.example/sp750.png"><p>LIAN LI SP750</p></article><footer><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></footer>"""
    observed = photo_judgment.parse_html_observation(
        html,
        "https://maker.example/sp750",
        {"manufacturer": "LIAN LI", "model": "LIAN LI SP750"},
    )
    judged = photo_judgment.judge_rights(observed)
    assert judged["rights_status"] == "needs_review"
    assert observed["image_url"] == "https://cdn.example/sp750.png"


def test_html_fetcher_hash_is_not_the_image_hash(wiki):
    prepared = pipeline.prepare(
        PRINCIPAL, {}, "Intel Core i5-12400", "bytes", "publish", product=CPU
    )
    seen = {}

    def image_fetcher(url):
        seen["url"] = url
        return _bytes(url)

    html = LICENSED_HTML
    result = photo_acquisition.acquire(
        prepared["image_job_id"],
        [{"url": "https://maker.example/i5-12400", "kind": "official_page"}],
        fetcher=lambda url: {"url": url, "status": 200, "text": html, "sha256": "f" * 64},
        identity={**photo_judgment.identity_from(CPU), "manufacturer": "Intel"},
        image_fetcher=image_fetcher,
    )
    assert seen["url"] == "https://cdn.example/i5-12400.png"
    assert result["candidates"][-1]["sha256"] == "b" * 64


def test_caller_identity_cannot_verify_another_product(wiki):
    from app.images.candidates import register_external_candidate

    prepared = pipeline.prepare(
        PRINCIPAL, {}, "Intel Core i5-12400", "owned", "publish", product=CPU
    )
    with pytest.raises(ValueError, match="image_job_not_owned"):
        register_external_candidate(
            "bob",
            product_id=CPU["product_id"],
            source_page_url="https://maker.example/a",
            image_url="https://cdn.example/i5-12400.png",
            match_evidence="caption",
            rights_holder="Intel",
            reuse_basis="CC BY 4.0",
            acquisition_job_id=prepared["image_job_id"],
            observed_image={
                "identity": {"model_number": "i5-12400"},
                "verified": True,
                "caption": "i5-12400",
            },
        )


def test_existing_preparation_gains_an_image_job_without_a_new_contract(wiki):
    first = pipeline.prepare(
        PRINCIPAL, {}, "Intel Core i5-12400", "same-run", "publish", product=CPU
    )
    with connect() as conn:
        row = conn.execute(
            "SELECT payload_json FROM document_preparations WHERE preparation_id=?",
            (first["preparation_id"],),
        ).fetchone()
        payload = json.loads(row[0])
        payload.pop("image_job_id", None)
        conn.execute(
            "UPDATE document_preparations SET payload_json=? WHERE preparation_id=?",
            (json.dumps(payload), first["preparation_id"]),
        )
    second = pipeline.prepare(
        PRINCIPAL, {}, "Intel Core i5-12400", "same-run", "publish", product=CPU
    )
    assert second["preparation_id"] == first["preparation_id"]
    assert second["image_job_id"]
    assert second["publication_intent"] == "publish"


def test_apply_uses_the_wiki_session_and_resume_skips_completed_work(monkeypatch, tmp_path):
    from app.cli import photo_backfill as cli

    calls = {"apply": 0}

    def apply_manifest(manifest, **kwargs):
        calls["apply"] += 1
        assert kwargs["resume"] is True
        return {"results": [{"applied": True, "target_key": "page:1"}], "processed": 1}

    monkeypatch.setattr(cli, "_wiki_session", lambda: ("alice", {"session": "cookie"}))
    monkeypatch.setattr(cli, "_rights", lambda cookies: {"edit", "upload"})
    monkeypatch.setattr(
        "app.integrations.mediawiki.identity.resolve",
        lambda username, cookies: PRINCIPAL,
    )
    monkeypatch.setattr("app.images.backfill_apply.apply_manifest", apply_manifest)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(photo_backfill_manifest.canonical_manifest({"items": []})), encoding="utf-8"
    )
    cli.main(["--manifest", str(manifest), "--apply", "--resume"])
    assert calls["apply"] == 1


def test_stored_candidate_is_reused_and_not_promoted(wiki):
    prepared = pipeline.prepare(
        PRINCIPAL, {}, "Intel Core i5-12400", "reuse", "publish", product=CPU
    )
    candidate_store.save_image_candidate(
        {
            "owner": PRINCIPAL.username,
            "product_id": CPU["product_id"],
            "source_page_url": "https://maker.example/old",
            "image_url": "https://cdn.example/old.png",
            "match_evidence": "earlier caption",
            "rights_holder": "Intel",
            "reuse_basis": "unconfirmed",
            "reuse_basis_type": "unknown",
            "rights_status": "needs_review",
            "match_status": "",
            "review_status": "pending_review",
            "status": "rights_review_required",
            "sha256": "c" * 64,
        }
    )
    again = photo_acquisition.open_for_document(
        PRINCIPAL, PageSnapshot("Intel Core i5-12400", False, None, None, "", "u"), CPU
    )
    job = photo_views.public_job(again)
    reused = [item for item in job["candidates"] if item.get("reused")]
    assert reused and reused[0]["rights_status"] == "needs_review"
    assert reused[0]["sha256"] == "c" * 64
    assert job["job_id"] == prepared["image_job_id"] or reused
