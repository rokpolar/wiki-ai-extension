"""Representative-image acquisition, backfill and publication separation."""

import asyncio
import json

import pytest

from app.collection import dataset
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import document_candidates as candidates
from app.plugin import document_pipeline as pipeline
from app.plugin import photo_acquisition as photos
from app.plugin import publication_engine
from app.plugin.principal import DraftPrincipal
from app.storage.pipeline import connect
from tests.test_draft_publication import PRINCIPAL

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
VERIFIED = {
    "observed_file_status": "verified",
    "filename": "i5-12400.png",
    "url": "https://wiki.test/images/i5-12400.png",
    "caption": "i5-12400",
    "models": ["i5-12400"],
    "page_text": "Intel i5-12400 https://creativecommons.org/licenses/by/4.0/ CC BY 4.0",
    "links": ["https://creativecommons.org/licenses/by/4.0/"],
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "license_name": "CC BY 4.0",
    "rights_holder": "Intel",
    "reuse_basis_type": "creative_commons",
    "sha256": "a" * 64,
    "transient": False,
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
    named = photos.identity_from({"model": "AXP90-X53"}, "AXP90-X53")
    assert (
        photos.judge_product_match(named, {"verified": True, "caption": "AXP90-X53"})[
            "match_status"
        ]
        == "needs_review"
    )
    identity = photos.identity_from(
        {"model": "AXP90-X53", "model_number": "AXP90-X53", "manufacturer": "Intel"},
        "AXP90-X53",
    )
    shared = photos.judge_product_match(
        identity, {"models": ["AXP90-X53"], "colors": ["블랙", "화이트"], "caption": "AXP90-X53"}
    )
    assert shared["match_status"] == "needs_review"
    mismatch = photos.judge_product_match(
        {**identity, "hardware_revision": "v2"},
        {"models": ["AXP90-X47"], "caption": "AXP90-X47"},
    )
    assert mismatch["match_status"] == "rejected" and mismatch["failure_reason"] == "model_mismatch"
    official = photos.judge_rights(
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
    monkeypatch.setattr(photos, "default_file_lookup", lambda filename: VERIFIED)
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
    job = photos.public_job(prepared["image_job_id"])
    assert job["match_status"] == "verified" and job["rights_status"] == "verified"
    assert job["file_status"] == "verified"
    assert job["search"]["complete"] is False


def test_external_verified_image_official_without_rights_and_model_mismatch(wiki):
    prepared = pipeline.prepare(PRINCIPAL, {}, "AXP90-X53", "ext", "publish", product=CPU)
    html = """<article data-rights-holder="Intel" data-license-name="CC BY 4.0" data-reuse-basis="creative_commons">
        <img src="https://cdn.example/a.png"><p>Intel i5-12400</p>
        <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""
    fetched = {"url": "https://maker.example/a", "status": 200, "text": html, "sha256": "b" * 64}

    def fetch(url):
        return fetched

    acquired = photos.acquire(
        prepared["image_job_id"],
        [{"url": "https://maker.example/a", "kind": "official_page", "verified": True}],
        fetcher=fetch,
        identity={**photos.identity_from(CPU), "manufacturer": "Intel"},
        upload=False,
    )
    assert acquired["rights_status"] == "verified"
    assert acquired["match_status"] == "verified"
    assert acquired["search"]["complete"] is False
    unclear = photos.acquire(
        prepared["image_job_id"],
        [{"url": "https://maker.example/official", "kind": "official_media"}],
        fetcher=lambda url: {
            "url": url,
            "status": 200,
            "text": "<p>Intel i5-12400 official photo</p>",
        },
        identity=photos.identity_from(CPU),
        upload=False,
    )
    assert unclear["rights_status"] == "needs_review"
    mismatch = photos.judge_product_match(
        photos.identity_from(CPU), {"models": ["AXP90-X47"], "caption": "AXP90-X47"}
    )
    assert mismatch["failure_reason"] == "model_mismatch"


def test_skipped_search_and_missing_photo_still_publish_and_remain_pending(wiki, monkeypatch):
    monkeypatch.setattr(
        photos, "default_file_lookup", lambda filename: {"observed_file_status": "missing"}
    )
    prepared, checked, result = _publish(wiki, product={**CPU, "official_source_url": ""})
    assert result["published"] is True, result
    assert "photo_tracking_error" not in result, result.get("photo_tracking_error")
    assert "사진=" not in checked["wikitext"]
    rows = dataset.photo_backfill(PRINCIPAL.username)
    assert rows and rows[0]["reason"] == "search_not_performed"
    assert rows[0]["search"]["complete"] is False
    job = photos.public_job(prepared["image_job_id"])
    assert job["failure_reason"] == "search_not_performed"


def test_upload_failure_does_not_erase_a_published_article(wiki, monkeypatch):
    calls = {"upload": 0}

    def explode(selected):
        calls["upload"] += 1
        raise TimeoutError("lost")

    monkeypatch.setattr(
        photos,
        "default_file_lookup",
        lambda filename: {"observed_file_status": "missing", "transient": False},
    )
    prepared, checked, result = _publish(wiki)
    acquired = photos.acquire(
        prepared["image_job_id"],
        [{"url": "https://cdn.example/a.png", "kind": "commons_external"}],
        fetcher=lambda url: {
            "url": url,
            "status": 200,
            "text": """<article data-rights-holder="Intel" data-license-name="CC BY 4.0" data-reuse-basis="creative_commons"><img src="https://cdn.example/a.png"><p>Intel i5-12400</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>""",
            "sha256": "c" * 64,
        },
        identity={**photos.identity_from(CPU), "manufacturer": "Intel"},
        upload=True,
        uploader=explode,
        file_lookup=lambda name: {"observed_file_status": "missing"},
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
    manifest = photos.canonical_manifest(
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
    first = photos.apply_manifest(
        manifest,
        reader=lambda page_id, title: page,
        writer=lambda *a, **k: writes.append(a),
        file_lookup=lambda name: VERIFIED,
        renderer=lambda text: text,
        uploader=lambda observed: (_ for _ in ()).throw(AssertionError("upload")),
    )
    second = photos.apply_manifest(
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
            raise RuntimeError("conflict")
        writes.append(revision)
        state["wikitext"] = text
        state["revision_id"] = 5
        return {"revision_id": 5, "wikitext": text}

    manifest = photos.canonical_manifest(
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
    result = photos.apply_manifest(
        manifest,
        reader=reader,
        writer=writer,
        file_lookup=lambda name: VERIFIED,
        renderer=lambda text: text,
        uploader=lambda observed: {"filename": "i5-12400.png"},
    )
    assert result["results"][0]["applied"] is True
    assert photos.photo_value(state["wikitext"]) == "i5-12400.png"
    assert photos.same_non_photo(TEXT, state["wikitext"])


def test_changed_manifest_target_is_not_applied_as_is():
    manifest = photos.canonical_manifest(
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
    result = photos.apply_manifest(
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
    updated = photos.apply_photo_field(TEXT, "i5-12400.png")
    assert photos.same_non_photo(TEXT, updated["wikitext"])
    assert photos.photo_value(updated["wikitext"]) == "i5-12400.png"
    changed = TEXT.replace("설명이다.", "다른 설명이다.")
    assert not photos.same_non_photo(TEXT, changed)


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

    monkeypatch.setattr(photos, "connect", fail_connect)
    manifest = photos.plan_revisions(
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
    assert photos.public_job(prepared["image_job_id"])["locked"] is True
    other = DraftPrincipal("bob", "other-wiki", 2, "other-account")
    photos.open_for_document(
        other, PageSnapshot("Other", False, None, None, "", "u"), {"product_id": "other:product"}
    )
    assert all(
        row["owner"] == PRINCIPAL.username for row in dataset.photo_backfill(PRINCIPAL.username)
    )
    assert dataset.photo_backfill("bob") == []


def test_prepare_lookup_limit_is_not_completion(wiki):
    prepared = pipeline.prepare(PRINCIPAL, {}, "AXP90-X53", "limit", "publish", product=CPU)
    limited = photos.prepare_probe(
        prepared["image_job_id"],
        PageSnapshot("AXP90-X53", True, 1, "t", TEXT, "u", 9, 0),
        CPU,
        file_lookup=lambda filename: VERIFIED,
        budget=photos.Budget(0, 5),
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
            return {**VERIFIED, "filename": "i5-12400.png"}
        return {"observed_file_status": "missing"}

    html = """<article data-rights-holder="Intel" data-license-name="CC BY 4.0" data-reuse-basis="creative_commons">
        <img src="https://cdn.example/i5-12400.png"><p>Intel i5-12400</p>
        <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""
    result = photos.acquire(
        prepared["image_job_id"],
        [{"url": "https://cdn.example/i5-12400.png", "kind": "commons_external"}],
        fetcher=lambda url: {"url": url, "status": 200, "text": html, "sha256": "d" * 64},
        identity={**photos.identity_from(CPU), "manufacturer": "Intel"},
        upload=True,
        uploader=uploader,
        file_lookup=lookup,
    )
    assert calls["upload"] == 1
    assert result["upload_status"] == "recovered"
    assert result["wiki_filename"] == "i5-12400.png"


def test_cli_apply_without_a_connection_does_not_write(tmp_path, monkeypatch, capsys):
    from app.cli import photo_backfill as cli

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(photos.canonical_manifest({"items": []})), encoding="utf-8")
    with pytest.raises(SystemExit) as raised:
        cli.main(
            ["--manifest", str(manifest), "--apply", "--output", str(tmp_path / "report.json")]
        )
    assert raised.value.code == 2
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["applied"] is False
    assert report["hold_reason"] == "connection_or_permission_missing"
    assert "token" not in json.dumps(report).lower()
