"""Image-specific backfill rights and provenance evidence."""

import app.images.backfill_apply as photo_backfill_apply
import app.images.candidates_store as candidate_store
import app.images.judgment as photo_judgment
from app.storage.pipeline import connect
from tests.support.draft_publication import PRINCIPAL
from tests.support.photo_acquisition import VERIFIED
from tests.support.photo_backfill_defects import _candidate, _item, _manifest, _page
from tests.support.photo_dependencies import patch_photo_dependency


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
