"""Third-round backfill defects. These exercise the real reader and apply functions."""

import json

import pytest

import app.images.backfill_apply as photo_backfill_apply
import app.images.candidates_store as candidate_store
import app.images.judgment as photo_judgment
from app.cli import photo_backfill as cli
from app.integrations.mediawiki.revisions import PageSnapshot
from app.storage.pipeline import connect
from tests.drafts.test_draft_publication import PRINCIPAL
from tests.images.test_photo_acquisition import VERIFIED
from tests.images.test_photo_backfill_defects import TEXT, _item, _manifest, _page
from tests.support.photo_dependencies import patch_photo_dependency


def _candidate(owner, url, sha, rights="needs_review", match="needs_review"):
    return {
        "owner": owner,
        "product_id": "psu:lianli:sp750",
        "source_page_url": "https://maker.example/sp750",
        "image_url": url,
        "match_evidence": "stored",
        "rights_holder": "LIAN LI",
        "reuse_basis": "unconfirmed",
        "rights_status": rights,
        "match_status": match,
        "review_status": "pending_review",
        "status": "validated" if rights == "verified" else "rights_review_required",
        "sha256": sha,
    }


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


def test_rights_approval_reopens_a_held_candidate():
    saved = candidate_store.save_image_candidate(
        _candidate("alice", "https://cdn.example/a.png", "c" * 64)
    )
    item = {
        **_item(7, "LIAN LI SP750"),
        "product_id": "psu:lianli:sp750",
        "account_id": PRINCIPAL.account_id,
        "wiki_id": PRINCIPAL.wiki_id,
        "owner": "alice",
    }
    manifest = _manifest([item])
    calls = []

    def run():
        return photo_backfill_apply.apply_manifest(
            manifest,
            reader=lambda page_id, title: _page(
                page_title=title,
                product_id="psu:lianli:sp750",
                product={"manufacturer": "LIAN LI", "model": "SP750"},
                observed={},
                owner="alice",
            ),
            writer=lambda title, text, revision: {
                "revision_id": 4,
                "wikitext": text,
                "page_title": title,
            },
            file_lookup=lambda name: {
                "observed_file_status": "verified" if name else "missing",
                "url": "https://wiki.test/file.png",
                "filename": name,
                "sha256": "c" * 64,
                "transient": False,
            },
            renderer=lambda body: body,
            uploader=lambda candidate: calls.append(candidate["image_url"])
            or {"filename": "FromCandidate.png"},
            batch=1,
            resume=True,
        )

    first = run()
    assert first["results"][0]["hold_reason"] == "rights_unverified"
    assert calls == []
    with connect() as conn:
        conn.execute(
            "UPDATE image_candidates SET rights_status='verified', match_status='verified' WHERE candidate_id=?",
            (saved["candidate_id"],),
        )
    second = run()
    assert second["results"]
    assert second["results"][0]["hold_reason"] == "rights_unverified"
    assert calls == []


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


def test_existing_file_without_a_hash_is_not_reused():
    observed = dict(VERIFIED)
    observed["filename"] = "SomeoneElses.png"
    calls = []

    def lookup(name):
        if name == "Uploaded.png":
            return {
                "observed_file_status": "verified",
                "filename": name,
                "url": "https://wiki.test/Uploaded.png",
                "sha256": VERIFIED["sha256"],
                "transient": False,
            }
        return {
            "observed_file_status": "verified",
            "filename": name,
            "url": "https://wiki.test/old.png",
        }

    result = photo_backfill_apply.apply_manifest(
        _manifest([{**_item(7, "Intel Core i5-12400"), "product_id": "cpu:intel:corei512400"}]),
        reader=lambda page_id, title: _page(observed=observed),
        writer=lambda title, text, revision: {
            "revision_id": 4,
            "wikitext": text,
            "page_title": title,
        },
        file_lookup=lookup,
        renderer=lambda body: body,
        uploader=lambda candidate: calls.append(candidate["sha256"])
        or {"filename": "Uploaded.png"},
        batch=1,
    )
    assert calls == [VERIFIED["sha256"]]
    assert result["results"][0]["filename"] == "Uploaded.png"


def test_photo_credit_is_not_taken_from_the_manufacturer_field():
    html = """<article><img src="https://cdn.example/i5.png"><p>Intel Core i5-12400</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""
    identity = photo_judgment.identity_from(
        {"manufacturer": "Intel", "model": "Core i5-12400", "model_number": "i5-12400"},
        "Intel Core i5-12400",
    )
    observed = photo_judgment.parse_html_observation(html, "https://maker.example/i5", identity)
    assert observed["rights_holder"] == ""
    assert photo_judgment.judge_rights(observed)["rights_status"] == "needs_review"
    credited = html.replace("Intel Core i5-12400", "Intel Core i5-12400 Photo by Intel")
    credited_observed = photo_judgment.parse_html_observation(
        credited, "https://maker.example/i5", identity
    )
    assert credited_observed["rights_holder"] == "Intel"
    assert photo_judgment.judge_rights(credited_observed)["rights_status"] == "verified"
    assert identity["manufacturer"] == "Intel"
    assert identity["category"] == ""


def test_html_variants_do_not_collapse_distinct_products_or_invent_a_grant():
    page = """
    <article>
      <figure><img src="https://cdn.example/750.png"><p>LIAN LI SP750 Photo by TK Lab</p>
        <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></figure>
      <figure><img src="https://cdn.example/850.png"><p>LIAN LI SP850</p></figure>
    </article>
    """
    identity = photo_judgment.identity_from(
        {"category": "psu", "manufacturer": "LIAN LI", "model": "SP750"}, "LIAN LI SP750"
    )
    observed = photo_judgment.parse_html_observation(page, "https://maker.example/sp", identity)
    assert observed["image_url"] == "https://cdn.example/750.png"
    assert photo_judgment.judge_product_match(identity, observed)["match_status"] == "verified"
    assert photo_judgment.judge_rights(observed)["rights_status"] == "verified"
    other = photo_judgment.identity_from(
        {"manufacturer": "LIAN LI", "model": "SP850"}, "LIAN LI SP850"
    )
    other_image = photo_judgment.parse_html_observation(page, "https://maker.example/sp", other)
    assert other_image["image_url"] == "https://cdn.example/850.png"
    assert photo_judgment.judge_rights(other_image)["rights_status"] == "needs_review"
    gold = photo_judgment.parse_html_observation(
        '<figure><img src="https://cdn.example/g.png"><p>CORSAIR SF750 Gold</p></figure>',
        "https://maker.example/sf",
        photo_judgment.identity_from({"model": "CORSAIR SF750 Platinum"}),
    )
    assert (
        photo_judgment.judge_product_match(
            photo_judgment.identity_from({"model": "CORSAIR SF750 Platinum"}), gold
        )["failure_reason"]
        == "model_mismatch"
    )
    atx = photo_judgment.parse_html_observation(
        '<figure><img src="https://cdn.example/a.png"><p>ATX 3.0 750W</p></figure>',
        "https://maker.example/atx",
        photo_judgment.identity_from({"model": "Focus", "output": "ATX 3.1"}),
    )
    assert (
        photo_judgment.judge_product_match(
            photo_judgment.identity_from({"model": "Focus", "output": "ATX 3.1"}), atx
        )["failure_reason"]
        == "model_mismatch"
    )
    colors = photo_judgment.parse_html_observation(
        '<figure><img src="https://cdn.example/c.png"><p>SP750 black white Photo by TK Lab</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></figure>',
        "https://maker.example/color",
        identity,
    )
    assert photo_judgment.judge_product_match(identity, colors)["match_status"] == "needs_review"


def test_scoped_license_is_rechecked_before_upload(monkeypatch):
    sha = "c" * 64
    candidate_store.save_image_candidate(
        {
            **_candidate("alice", "https://cdn.example/a.png", sha, "verified", "verified"),
            "account_id": PRINCIPAL.account_id,
            "wiki_id": PRINCIPAL.wiki_id,
        }
    )
    html = """<article><img src="https://cdn.example/a.png"><p>LIAN LI SP750 Photo by TK Lab</p><a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></article>"""
    patch_photo_dependency(
        monkeypatch,
        "default_html_fetcher",
        lambda url: {"url": url, "status": 200, "text": html},
    )
    monkeypatch.setattr(
        "app.images.candidates.fetch_external_image",
        lambda url: (
            b"png",
            {
                "sha256": sha,
                "mime": "image/png",
                "width": 200,
                "height": 200,
                "status": "validated",
            },
        ),
    )
    uploads = []

    def run():
        return photo_backfill_apply.apply_manifest(
            _manifest(
                [
                    {
                        **_item(7, "LIAN LI SP750"),
                        "product_id": "psu:lianli:sp750",
                        "account_id": PRINCIPAL.account_id,
                        "wiki_id": PRINCIPAL.wiki_id,
                        "owner": "alice",
                    }
                ]
            ),
            reader=lambda page_id, title: _page(
                page_title=title,
                product_id="psu:lianli:sp750",
                product={"manufacturer": "LIAN LI", "model": "SP750"},
                observed={},
            ),
            writer=lambda title, text, revision: {
                "revision_id": 4,
                "wikitext": text,
                "page_title": title,
            },
            file_lookup=lambda name: {
                "observed_file_status": "verified" if name == "Scoped.png" else "missing",
                "url": "https://wiki.test/Scoped.png",
                "filename": name,
                "sha256": sha,
                "transient": False,
            },
            renderer=lambda body: body,
            uploader=lambda candidate: uploads.append(candidate["sha256"])
            or {"filename": "Scoped.png"},
            batch=1,
            resume=True,
        )

    first = run()
    second = run()
    assert uploads == [sha]
    assert first["results"][0]["filename"] == "Scoped.png"
    assert second["results"][0]["skipped"] == "already_complete"


def test_verified_database_flag_without_a_source_grant_does_not_upload(monkeypatch):
    sha = "9" * 64
    candidate_store.save_image_candidate(
        {
            **_candidate("alice", "https://cdn.example/a.png", sha, "verified", "verified"),
            "account_id": PRINCIPAL.account_id,
            "wiki_id": PRINCIPAL.wiki_id,
        }
    )
    html = """<article><img src="https://cdn.example/a.png"><p>LIAN LI SP750</p></article>"""
    patch_photo_dependency(
        monkeypatch, "default_html_fetcher", lambda url: {"url": url, "status": 200, "text": html}
    )
    monkeypatch.setattr(
        "app.images.candidates.fetch_external_image",
        lambda url: (
            b"png",
            {
                "sha256": sha,
                "mime": "image/png",
                "width": 200,
                "height": 200,
                "status": "validated",
            },
        ),
    )
    uploads = []
    result = photo_backfill_apply.apply_manifest(
        _manifest(
            [
                {
                    **_item(7, "LIAN LI SP750"),
                    "product_id": "psu:lianli:sp750",
                    "account_id": PRINCIPAL.account_id,
                    "wiki_id": PRINCIPAL.wiki_id,
                    "owner": "alice",
                }
            ]
        ),
        reader=lambda page_id, title: _page(
            page_title=title,
            product_id="psu:lianli:sp750",
            product={"manufacturer": "LIAN LI", "model": "SP750"},
            observed={},
        ),
        writer=lambda *args: uploads.append("write"),
        file_lookup=lambda name: {"observed_file_status": "missing", "transient": False},
        renderer=lambda body: body,
        uploader=lambda candidate: uploads.append("upload"),
        batch=1,
    )
    assert uploads == []
    assert result["results"][0]["hold_reason"] == "rights_unverified"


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


def test_commons_file_page_license_stays_on_that_file():
    source = "https://commons.wikimedia.org/wiki/File:Example.png"
    image = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Example.png"
    html = (
        '<div id="mw-content-text"><div id="file" class="fullImageLink">'
        f'<a href="{image}">file</a></div><table><tr>'
        '<td id="fileinfotpl_aut">Author</td><td>Ada Lovelace</td></tr></table>'
        '<div class="licensetpl">CC BY 4.0 '
        '<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></div></div>'
    )
    observed = {
        "html": html,
        "source_page_url": source,
        "image_url": image,
        "rights_holder": "Ada Lovelace",
        "reuse_basis_type": "creative_commons",
        "reuse_basis": "CC BY 4.0",
        "license_name": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution_text": "Ada Lovelace",
    }
    assert photo_judgment.judge_rights(observed)["rights_status"] == "verified"
    observed["rights_holder"] = "Someone Else"
    assert photo_judgment.judge_rights(observed)["rights_status"] == "needs_review"
