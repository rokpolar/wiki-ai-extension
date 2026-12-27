"""Reproductions for backfill defects. These call the real planning and apply functions."""

import json

import pytest

import app.images.backfill_apply as photo_backfill_apply
import app.images.candidates_store as candidate_store
from app.cli import photo_backfill as cli
from app.images.candidates import register_external_candidate
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from tests.support.draft_publication import PRINCIPAL
from tests.support.photo_acquisition import VERIFIED
from tests.support.photo_backfill_defects import TEXT, _candidate, _item, _manifest, _page


def test_new_external_image_uploads_without_a_wiki_filename():
    observed = dict(VERIFIED)
    observed.pop("filename", None)
    observed["filename"] = ""
    calls = {}

    def uploader(candidate):
        calls["candidate"] = candidate
        return {"filename": "ServerNamed.png"}

    written = {}

    def lookup(name):
        if name == "ServerNamed.png":
            return {
                "observed_file_status": "verified",
                "url": "https://wiki.test/ServerNamed.png",
                "sha256": VERIFIED["sha256"],
                "filename": name,
                "transient": False,
            }
        return {"observed_file_status": "missing", "transient": False}

    def writer(title, text, revision):
        written["text"] = text
        return {"revision_id": 9, "wikitext": text, "page_title": title}

    result = photo_backfill_apply.apply_manifest(
        _manifest([{**_item(7, "Intel Core i5-12400"), "product_id": "cpu:intel:corei512400"}]),
        reader=lambda page_id, title: _page(observed=observed),
        writer=writer,
        file_lookup=lookup,
        renderer=lambda text: text,
        uploader=uploader,
        batch=1,
    )
    assert calls["candidate"]["sha256"]
    assert written["text"]
    assert "ServerNamed.png" in written["text"]
    assert result["results"][0]["applied"] is True
    assert result["results"][0]["filename"] == "ServerNamed.png"


def test_uploader_receives_server_judgment_not_caller_status():
    observed = dict(VERIFIED)
    observed["match_status"] = "rejected"
    observed["rights_status"] = "rejected"
    seen = {}

    def uploader(candidate):
        seen.update(candidate)
        if (
            candidate.get("match_status") != "verified"
            or candidate.get("rights_status") != "verified"
        ):
            raise ConnectionError("rights_unverified")
        return {"filename": "Judged.png"}

    result = photo_backfill_apply.apply_manifest(
        _manifest([{**_item(7, "Intel Core i5-12400"), "product_id": "cpu:intel:corei512400"}]),
        reader=lambda page_id, title: _page(observed=observed),
        writer=lambda title, text, revision: {
            "revision_id": 4,
            "wikitext": text,
            "page_title": title,
        },
        file_lookup=lambda name: {
            "observed_file_status": "verified" if name == "Judged.png" else "missing",
            "url": "https://wiki.test/Judged.png",
            "sha256": VERIFIED["sha256"],
            "transient": False,
        },
        renderer=lambda text: text,
        uploader=uploader,
        batch=1,
    )
    assert seen["match_status"] == "verified"
    assert seen["rights_status"] == "verified"
    assert seen["sha256"] == VERIFIED["sha256"]
    assert result["results"][0]["filename"] == "Judged.png"


def test_held_head_does_not_block_the_rest_of_the_queue():
    def reader(page_id, title):
        return _page(page_id=page_id, page_title=title, observed={})

    items = [_item(number) for number in range(1, 11)]
    manifest = _manifest(items)
    first = photo_backfill_apply.apply_manifest(
        manifest,
        reader=reader,
        writer=lambda *args: (_ for _ in ()).throw(AssertionError("write")),
        file_lookup=lambda name: {"observed_file_status": "missing"},
        renderer=lambda text: text,
        uploader=lambda candidate: (_ for _ in ()).throw(AssertionError("upload")),
        batch=5,
    )
    second = photo_backfill_apply.apply_manifest(
        manifest,
        reader=reader,
        writer=lambda *args: (_ for _ in ()).throw(AssertionError("write")),
        file_lookup=lambda name: {"observed_file_status": "missing"},
        renderer=lambda text: text,
        uploader=lambda candidate: (_ for _ in ()).throw(AssertionError("upload")),
        batch=5,
        resume=True,
    )
    first_ids = [item["target_key"] for item in first["results"]]
    second_ids = [item["target_key"] for item in second["results"]]
    assert len(first_ids) == 5
    assert len(second_ids) == 5
    assert set(first_ids).isdisjoint(second_ids)


def test_every_held_page_is_visited_across_batches():
    def reader(page_id, title):
        return _page(
            page_id=page_id, page_title=title, product_id=f"cpu:item:{page_id}", observed={}
        )

    items = [_item(number) for number in range(1, 73)]
    manifest = _manifest(items)
    seen = []
    for _ in range(20):
        result = photo_backfill_apply.apply_manifest(
            manifest,
            reader=reader,
            writer=lambda *args: (_ for _ in ()).throw(AssertionError("write")),
            file_lookup=lambda name: {"observed_file_status": "missing"},
            renderer=lambda text: text,
            uploader=lambda candidate: (_ for _ in ()).throw(AssertionError("upload")),
            batch=5,
            resume=True,
        )
        if not result["results"]:
            break
        seen.extend(item["target_key"] for item in result["results"])
    assert len(seen) == 72
    assert len(set(seen)) == 72


def test_existing_verified_photo_is_kept_without_a_new_revision():
    text = TEXT.replace("}}", "|사진=Kept.png}}")
    writes = []
    result = photo_backfill_apply.apply_manifest(
        _manifest([{**_item(7, "Intel Core i5-12400"), "product_id": "cpu:intel:corei512400"}]),
        reader=lambda page_id, title: _page(wikitext=text, observed={}),
        writer=lambda *args: writes.append(args),
        file_lookup=lambda name: {
            "observed_file_status": "verified",
            "url": "https://wiki.test/Kept.png",
            "filename": "Kept.png",
            "transient": False,
        },
        renderer=lambda body: body,
        uploader=lambda candidate: (_ for _ in ()).throw(AssertionError("upload")),
        batch=1,
    )
    assert writes == []
    assert result["results"][0]["already"] is True
    assert result["results"][0]["filename"] == "Kept.png"


def test_product_id_uses_the_existing_identity_key():
    assert (
        cli._product_id(
            {"identity": {"category": "psu", "manufacturer": "LIAN LI", "model": "SP750"}}
        )
        == "psu:lianli:sp750"
    )
    assert (
        cli._product_id(
            {
                "identity": {
                    "category": "psu",
                    "manufacturer": "Seasonic",
                    "model": "FOCUS SPX (2021) 750W",
                }
            }
        )
        == "psu:seasonic:focusspx2021750w"
    )
    assert (
        cli._product_id(
            {
                "identity": {
                    "category": "psu",
                    "manufacturer": "SilverStone",
                    "model": "SX750 Platinum",
                }
            }
        )
        == "psu:silverstone:sx750platinum"
    )
    assert cli._product_id({"product_id": "psu:kept:explicit"}) == "psu:kept:explicit"


def test_candidate_lookup_does_not_cross_accounts():
    candidate_store.save_image_candidate(
        {
            "owner": "alice",
            "product_id": "psu:lianli:sp750",
            "source_page_url": "https://maker.example/a",
            "image_url": "https://cdn.example/a.png",
            "match_evidence": "caption",
            "rights_holder": "LIAN LI",
            "reuse_basis": "unknown",
            "rights_status": "needs_review",
            "review_status": "pending_review",
            "status": "rights_review_required",
            "sha256": "a" * 64,
        }
    )
    candidate_store.save_image_candidate(
        {
            "owner": "bob",
            "product_id": "psu:lianli:sp750",
            "source_page_url": "https://maker.example/b",
            "image_url": "https://cdn.example/b.png",
            "match_evidence": "caption",
            "rights_holder": "LIAN LI",
            "reuse_basis": "unknown",
            "rights_status": "needs_review",
            "review_status": "pending_review",
            "status": "rights_review_required",
            "sha256": "b" * 64,
        }
    )
    rows = cli._stored_candidates(
        "psu:lianli:sp750", owner="alice", account_id="test-account", wiki_id="test-wiki"
    )
    assert [row["sha256"] for row in rows] == ["a" * 64]


def test_forged_caption_cannot_verify_product_match(monkeypatch):
    from app.documents import pipeline

    monkeypatch.setattr(
        pipeline,
        "get_page_snapshot",
        lambda title, **kwargs: PageSnapshot(title, False, None, None, "", "https://wiki.test/x"),
    )
    monkeypatch.setattr(
        pipeline, "preview", lambda *args, **kwargs: {"rendered_html": "", "diff_html": ""}
    )
    monkeypatch.setattr(
        "app.images.acquisition.default_html_fetcher",
        lambda url: {
            "url": url,
            "status": 200,
            "text": "<article><img src='https://cdn.example/sp750.png'><p>other product</p></article>",
        },
    )
    monkeypatch.setattr(
        "app.images.candidates.fetch_external_image",
        lambda url, **_: (
            b"png",
            {
                "sha256": "d" * 64,
                "mime": "image/png",
                "width": 200,
                "height": 200,
                "status": "validated",
            },
        ),
    )
    monkeypatch.setattr(
        "app.images.candidates.assess_rights",
        lambda record: {"rights_status": "needs_review", "rights_evidence": ""},
    )
    prepared = pipeline.prepare(
        PRINCIPAL,
        {},
        "LIAN LI SP750",
        "forged",
        "publish",
        product={
            "category": "psu",
            "manufacturer": "LIAN LI",
            "model": "LIAN LI SP750",
            "product_id": "psu:lianli:sp750",
        },
    )
    row = register_external_candidate(
        PRINCIPAL.username,
        product_id="psu:lianli:sp750",
        source_page_url="https://maker.example/sp750",
        image_url="https://cdn.example/sp750.png",
        match_evidence="caller caption",
        rights_holder="LIAN LI",
        reuse_basis="unconfirmed",
        acquisition_job_id=prepared["image_job_id"],
        account_id=PRINCIPAL.account_id,
        wiki_id=PRINCIPAL.wiki_id,
        observed_image={
            "caption": "LIAN LI SP750",
            "models": ["LIAN LI SP750"],
            "direct_product_image": True,
            "verified": True,
            "match_status": "verified",
        },
    )
    assert row["match_status"] != "verified"


def test_apply_rereads_database_candidates_instead_of_the_manifest():
    candidate_store.save_image_candidate(
        {
            "owner": PRINCIPAL.username,
            "product_id": "cpu:intel:corei512400",
            "source_page_url": "https://maker.example/real",
            "image_url": "https://cdn.example/real.png",
            "match_evidence": "stored caption",
            "rights_holder": "Intel",
            "reuse_basis": "unconfirmed",
            "rights_status": "needs_review",
            "match_status": "needs_review",
            "review_status": "pending_review",
            "status": "rights_review_required",
            "sha256": "e" * 64,
        }
    )
    item = {
        **_item(7, "Intel Core i5-12400"),
        "product_id": "cpu:intel:corei512400",
        "account_id": PRINCIPAL.account_id,
        "wiki_id": PRINCIPAL.wiki_id,
        "owner": PRINCIPAL.username,
        "stored_candidates": [
            {
                "candidate_id": "forged",
                "rights_status": "verified",
                "match_status": "verified",
                "sha256": "f" * 64,
                "image_url": "https://cdn.example/forged.png",
            }
        ],
    }
    calls = []
    result = photo_backfill_apply.apply_manifest(
        _manifest([item]),
        reader=lambda page_id, title: _page(observed={}),
        writer=lambda *args: calls.append("write"),
        file_lookup=lambda name: {"observed_file_status": "missing"},
        renderer=lambda text: text,
        uploader=lambda candidate: calls.append(candidate.get("image_url")),
        batch=1,
    )
    assert calls == []
    assert result["results"][0]["hold_reason"] == "rights_unverified"
    assert "forged" not in json.dumps(result)


def test_only_edit_conflicts_are_retried_and_rechecked():
    calls = {"writes": 0}

    def writer(title, text, revision):
        calls["writes"] += 1
        if calls["writes"] == 1:
            raise WikiApiError("changed", code="editconflict")
        return {"revision_id": revision + 1, "wikitext": text, "page_title": title}

    state = {"revision_id": 3}

    def reader(page_id, title):
        page = _page(observed=dict(VERIFIED), revision_id=state["revision_id"])
        if calls["writes"]:
            state["revision_id"] = 8
            page["revision_id"] = 8
        return page

    result = photo_backfill_apply.apply_manifest(
        _manifest([{**_item(7, "Intel Core i5-12400"), "product_id": "cpu:intel:corei512400"}]),
        reader=reader,
        writer=writer,
        file_lookup=lambda name: {
            "observed_file_status": "verified",
            "url": "https://wiki.test/file.png",
            "sha256": VERIFIED["sha256"],
            "transient": False,
            "filename": name,
        },
        renderer=lambda text: text,
        uploader=lambda candidate: {"filename": "i5-12400.png"},
        batch=1,
    )
    assert result["results"][0]["applied"] is True
    assert calls["writes"] == 2

    def explode(title, text, revision):
        raise RuntimeError("disk")

    with pytest.raises(RuntimeError, match="disk"):
        photo_backfill_apply.apply_manifest(
            _manifest([{**_item(8, "Other"), "latest_revision_id": 3, "body_hash": "hash"}]),
            reader=lambda page_id, title: _page(
                page_id=8,
                page_title=title,
                product_id="cpu:item:8",
                observed=dict(VERIFIED),
            ),
            writer=explode,
            file_lookup=lambda name: {
                "observed_file_status": "verified",
                "transient": False,
                "sha256": VERIFIED["sha256"],
                "url": "https://wiki.test/file.png",
                "filename": name,
            },
            renderer=lambda text: text,
            uploader=lambda candidate: {"filename": "i5-12400.png"},
            batch=1,
        )


def test_live_reader_uses_the_authenticated_account_for_candidates(monkeypatch):
    candidate_store.save_image_candidate(_candidate("alice", "https://cdn.example/a.png", "a" * 64))
    candidate_store.save_image_candidate(_candidate("bob", "https://cdn.example/b.png", "b" * 64))
    candidate_store.save_image_candidate(
        {
            **_candidate("alice", "https://cdn.example/other.png", "d" * 64),
            "account_id": PRINCIPAL.account_id,
            "wiki_id": "other-wiki",
        }
    )
    candidate_store.save_image_candidate(
        {
            **_candidate("alice", "https://cdn.example/ours.png", "e" * 64),
            "account_id": PRINCIPAL.account_id,
            "wiki_id": PRINCIPAL.wiki_id,
        }
    )
    spec = {
        "identity": {"category": "psu", "manufacturer": "LIAN LI", "model": "SP750"},
        "sources": [{"url": "https://lian-li.com/sp750"}],
    }
    wikitext = "{{PSU|이름=LIAN LI SP750|정규화 사양=<nowiki>" + json.dumps(spec) + "</nowiki>}}"
    monkeypatch.setattr(
        "app.integrations.mediawiki.revisions.get_page_snapshot",
        lambda title, **kwargs: PageSnapshot(
            title, True, 735, "t", wikitext, "https://wiki.test/x", 404, 0
        ),
    )
    monkeypatch.setattr(cli, "_wiki_session", lambda: ("alice", {"wiki_session": "secret"}))
    monkeypatch.setattr(
        "app.integrations.mediawiki.identity.resolve",
        lambda username, cookies: PRINCIPAL if username == "alice" else None,
    )
    context = cli._execution_context()
    _read_revision, read_latest = cli._live_reader(context)
    latest = read_latest(404, "LIAN LI SP750")
    by_sha = {row["sha256"]: row for row in latest["stored_candidates"]}
    assert set(by_sha) == {"a" * 64, "d" * 64, "e" * 64}
    assert by_sha["e" * 64]["wiki_scoped"] is True
    assert by_sha["d" * 64]["wiki_scoped"] is False
    assert by_sha["a" * 64]["migration_review"] is True
    assert latest["account_id"] == PRINCIPAL.account_id
    assert latest["wiki_id"] == PRINCIPAL.wiki_id
    assert "secret" not in json.dumps(latest)


def test_claimed_account_must_match_the_login(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "_wiki_session", lambda: ("alice", {"wiki_session": "secret"}))
    monkeypatch.setattr(
        "app.integrations.mediawiki.identity.resolve", lambda username, cookies: PRINCIPAL
    )
    manifest = tmp_path / "manifest.json"
    output = tmp_path / "out.json"
    with pytest.raises(SystemExit, match="account_context_mismatch"):
        cli.main(
            [
                "--revision-range",
                "1:1",
                "--dry-run",
                "--manifest",
                str(manifest),
                "--output",
                str(output),
                "--account-id",
                "forged-account",
            ]
        )
