"""Image rights, host confirmation boundary, provenance and locked representative edits."""

import asyncio
import base64
import hashlib
import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup
from mcp.server.auth.provider import AccessToken
from mcp.server.elicitation import AcceptedElicitation
from mcp.shared.exceptions import MCPError

import app.images.candidates_store as candidate_store
import app.images.jobs as photo_jobs
import app.storage.db as db
from app.core.config import settings
from app.core.principal import DraftPrincipal
from app.images import candidates as images
from app.images import flow as photo_flow
from app.images import rights as image_rights
from app.images.authority import record_review
from app.integrations import http
from app.integrations.http import FetchResult
from app.integrations.mediawiki import uploads
from app.integrations.mediawiki.errors import WikiPermissionError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from app.mcp_server.main import mcp
from app.storage.pipeline import connect
from tests.image_samples import png
from tests.images.test_plugin_images import _candidate_kwargs, _Ctx, _verified
from tests.mcp_server.test_plugin import _stub_tool_auth
from tests.support.photo_dependencies import patch_photo_dependency
from tests.support.tool_dependencies import patch_tool_dependency

FIXTURES = Path(__file__).parents[1] / "fixtures" / "image_rights"


def _cc_kwargs():
    return {
        **_candidate_kwargs(),
        "rights_holder": "TK Lab",
        "reuse_basis_type": "creative_commons",
        "license_name": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution_text": "Photo by TK Lab",
        "reuse_basis": "CC BY 4.0 image-specific grant",
    }


def _source(kwargs, *, statement=None):
    return (
        f'<article><img src="{kwargs["image_url"]}"><p>{kwargs["rights_holder"]} '
        f'{statement or kwargs["license_name"]}</p><a rel="license" href="{kwargs["license_url"]}">'
        f'{kwargs["license_name"]}</a></article>'
    )


def _register(monkeypatch, kwargs=None, source=None, content=None, product_page=None):
    kwargs = kwargs or _cc_kwargs()
    content = content or png(640, 480)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, content))
    monkeypatch.setattr(
        image_rights,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {}, (source or _source(kwargs)).encode()),
    )

    # The live source keeps naming this exact image's product for the use-time recheck.
    linked = json.dumps(
        {"@type": "Product", "model": "T1", "sku": "T1", "image": kwargs["image_url"]}
    )
    link = f'<script type="application/ld+json">{linked}</script>'
    patch_photo_dependency(
        monkeypatch,
        "default_html_fetcher",
        lambda url: {
            "url": url,
            "status": 200,
            "text": product_page or (source or _source(kwargs)) + link,
        },
    )
    with connect() as conn:
        job_id = photo_jobs._insert_job(
            conn,
            account_id="test-account",
            wiki_id="test-wiki",
            owner="alice",
            key="product:" + kwargs["product_id"],
            product_id=kwargs["product_id"],
            title="FormD T1",
            page_id=None,
            review=0,
            created_at=1.0,
        )
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (json.dumps({"identity": {"model": "T1", "model_number": "T1"}}), job_id),
        )

    def lookup(name):
        checked = photo_flow.verify_wiki_file(name)
        content, download = images.fetch_external_image("https://wiki.test/files/" + name)
        return {
            "observed_file_status": "verified"
            if checked["status"] == "verified" and content is not None
            else "unavailable",
            "filename": name,
            "url": "https://wiki.test/files/" + name,
            "sha256": download.get("sha256"),
        }

    patch_photo_dependency(monkeypatch, "default_file_lookup", lookup)
    return images.register_external_candidate(
        "alice", account_id="test-account", wiki_id="test-wiki", **kwargs
    )


def _upload(candidate, ctx=None):
    # These tests exercise post-approval byte/provenance failures. Seed a real,
    # scoped administrator review rather than bypassing the authorization guard.
    stored = candidate_store.get_image_candidate(candidate["candidate_id"], "alice")
    if stored and stored.get("rights_status") == "verified":
        candidate_store.update_image_candidate(candidate["candidate_id"], match_status="verified")
        record_review(
            tools.WikiSession(username="alice", wiki_cookies={}, is_admin=True),
            DraftPrincipal("alice", "test-wiki", 1, "test-account"),
            candidate["candidate_id"],
            decision="approved",
            reason="Test fixture: exact model and published licence inspected",
        )
    return asyncio.run(
        mcp._tool_manager._tools["upload_image_candidate"].fn(
            candidate_id=candidate["candidate_id"], page_title="T1", ctx=ctx
        )
    )


@pytest.mark.parametrize(
    "kind,name,url",
    [
        ("creative_commons", "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"),
        ("creative_commons", "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"),
        (
            "public_domain",
            "CC0 Public Domain",
            "https://creativecommons.org/publicdomain/zero/1.0/",
        ),
        ("manufacturer_media_kit", "Media kit permission", "https://maker.example/permission"),
        ("explicit_permission", "Permission record", "https://maker.example/permission"),
    ],
)
def test_published_image_specific_grants_verify(monkeypatch, kind, name, url):
    kwargs = {**_cc_kwargs(), "reuse_basis_type": kind, "license_name": name, "license_url": url}
    if kind in {"manufacturer_media_kit", "explicit_permission"}:
        kwargs["reuse_basis"] = (
            "SFFWiki may reuse this product image in its public product documentation."
        )
    row = _register(monkeypatch, kwargs, _source(kwargs, statement=kwargs["reuse_basis"]))
    assert row["rights_status"] == "verified"
    assert row["status"] == "validated"
    assert row["sha256"] == hashlib.sha256(png(640, 480)).hexdigest()


@pytest.mark.parametrize(
    "basis",
    [
        "공식 홈페이지 사진",
        "판매 페이지에 공개",
        "구글 검색",
        "출처 링크 예정",
        "https://maker.example/t1",
    ],
)
def test_source_is_not_permission(monkeypatch, basis):
    row = _register(monkeypatch, {**_candidate_kwargs(), "reuse_basis": basis})
    assert row["rights_status"] == "needs_review"
    _stub_tool_auth(monkeypatch)
    assert _upload(row)["error_code"] == "rights_review_required"


def test_missing_rights_holder_rejected(monkeypatch):
    with pytest.raises(ValueError, match="rights_holder"):
        _register(monkeypatch, {**_cc_kwargs(), "rights_holder": " "})


@pytest.mark.parametrize(
    "change",
    [
        {"license_name": "unknown", "license_url": ""},
        {
            "license_name": "CC BY-NC 4.0",
            "license_url": "https://creativecommons.org/licenses/by-nc/4.0/",
        },
        {"attribution_text": ""},
        {
            "license_name": "CC BY 4.0",
            "license_url": "https://creativecommons.org.evil.test/licenses/by/4.0/",
        },
        {"reuse_basis_type": "user_owned"},
    ],
)
def test_unproven_and_nc_rights_need_review(monkeypatch, change):
    assert _register(monkeypatch, {**_cc_kwargs(), **change})["rights_status"] == "needs_review"


def test_footer_license_does_not_cover_unrelated_image(monkeypatch):
    kwargs = _cc_kwargs()
    source = f'<article><img src="{kwargs["image_url"]}">Third-party photo</article><footer>TK Lab <a href="{kwargs["license_url"]}">CC BY 4.0</a></footer>'
    assert _register(monkeypatch, kwargs, source)["rights_status"] == "needs_review"


@pytest.mark.parametrize("ctx", [None, _Ctx(error=MCPError(-32603, "not supported"))])
def test_verified_upload_never_calls_elicitation(monkeypatch, ctx):
    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch)
    _verified(monkeypatch, width=640, height=480)
    calls = []

    def upload(payload, **kw):
        calls.append(kw)
        return {
            "filename": "T1_hash.png",
            "upload_status": "uploaded",
            "provenance_status": "written",
        }

    monkeypatch.setattr(photo_flow, "upload_representative_image", upload)
    result = _upload(row, ctx)
    assert result["status"] == "verified"
    assert result["license"] == "CC BY 4.0"
    assert calls[0]["provenance"]["rights_status"] == "verified"
    if ctx:
        assert ctx.calls == 0
    recorded = candidate_store.get_image_candidate(row["candidate_id"], "alice")
    assert recorded["uploaded_at"]
    assert recorded["wiki_filename"] == "T1_hash.png"
    assert recorded["provenance_status"] == "written"


def test_upload_requires_oauth_write_scope(monkeypatch):
    _stub_tool_auth(monkeypatch)
    patch_tool_dependency(
        monkeypatch,
        "get_access_token",
        lambda: AccessToken(token="read", client_id="c", scopes=["wiki:read"]),
    )
    with pytest.raises(PermissionError, match="wiki:write"):
        _upload({"candidate_id": "does_not_matter"})


def test_upload_requires_live_approved_account(monkeypatch):
    _stub_tool_auth(monkeypatch, rejected="승인된 계정이 아닙니다")
    with pytest.raises(PermissionError, match="승인"):
        _upload({"candidate_id": "does_not_matter"})


def test_owner_boundary_and_rate_limit(monkeypatch):
    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch)
    candidate_store.update_image_candidate(row["candidate_id"], owner="bob")
    with pytest.raises(ValueError, match="찾을 수"):
        _upload(row)

    def denied(_):
        raise PermissionError("rate limit")

    monkeypatch.setattr(tools.rate_limit, "check_job", denied)
    with pytest.raises(PermissionError, match="rate limit"):
        _upload(row)


@pytest.mark.parametrize("content", [png(641, 480), b"<html>not an image</html>"])
def test_changed_or_invalid_bytes_never_upload(monkeypatch, content):
    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, content))
    uploader = MagicMock()
    monkeypatch.setattr(photo_flow, "upload_representative_image", uploader)
    assert _upload(row)["error_code"] == "invalid_image"
    uploader.assert_not_called()


@pytest.mark.parametrize("status", [403, 468])
def test_blocked_source_remains_distinct_from_rights(monkeypatch, status):
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, status, {}, b""))
    row = images.register_external_candidate("alice", **_cc_kwargs())
    assert row["error_code"] == "source_blocked"
    assert _upload(row)["error_code"] == "source_blocked"


def test_redirect_to_private_ip_is_blocked(monkeypatch):
    monkeypatch.setattr(
        http,
        "resolve_host",
        lambda host: ["10.0.0.1"] if host == "private.test" else ["93.184.216.34"],
    )
    session = MagicMock()
    response = MagicMock(status_code=302, headers={"Location": "http://private.test/p.png"})
    session.get.return_value = response
    monkeypatch.setattr(images, "build_public_session", lambda: session)
    _, result = images.fetch_external_image("https://maker.example/p.png")
    assert result["error_code"] == "source_blocked"
    assert session.get.call_count == 1
    assert session.get.call_args.kwargs["allow_redirects"] is False


def test_captcha_is_not_bypassed(monkeypatch):
    fetch = MagicMock(
        return_value=FetchResult("https://maker.example/p.png", 200, {}, b"<html>CAPTCHA</html>")
    )
    monkeypatch.setattr(images, "fetch", fetch)
    assert (
        images.fetch_external_image("https://maker.example/p.png")[1]["error_code"]
        == "invalid_image"
    )
    assert fetch.call_count == 1


def _provenance_upload(monkeypatch, *, duplicate=False, failure=False):
    row = _register(monkeypatch)
    site = MagicMock()
    site.upload.return_value = (
        {"result": "Warning", "warnings": {"duplicate": ["Existing.png"]}}
        if duplicate
        else {"result": "Success", "filename": "New.png"}
    )
    monkeypatch.setattr(uploads, "user_site", lambda _: site)
    read = MagicMock(return_value=PageSnapshot("File:x", True, 4, "t", "Human description", "u"))
    monkeypatch.setattr(uploads, "get_page_snapshot", read)

    def edit(title, text, **kw):
        assert kw["base_revision_id"] == 4
        if failure:
            raise ValueError("revision conflict")
        return PageSnapshot(title, True, 5, "t", text, "u")

    monkeypatch.setattr(uploads, "update_page", edit)
    payload = {
        "base64": base64.b64encode(png(640, 480)).decode(),
        "mime": "image/png",
        "filename": "T1.png",
    }
    result = uploads.upload_representative_image(
        payload,
        page_title="T1",
        task_id="t",
        wiki_cookies={"s": "private"},
        wiki_username="alice",
        provenance=row,
    )
    assert "description" in site.upload.call_args.kwargs
    assert site.upload.call_args.kwargs["ignore"] is False
    return result, site


@pytest.mark.parametrize("duplicate", [False, True])
def test_upload_and_duplicate_reuse_write_file_description(monkeypatch, duplicate):
    result, site = _provenance_upload(monkeypatch, duplicate=duplicate)
    assert result["filename"] == ("Existing.png" if duplicate else "New.png")
    assert result["provenance_status"] == "written"
    text = site.upload.call_args.kwargs["description"]
    for required in [
        "원본 출처",
        "원본 이미지",
        "TK Lab",
        "CC BY 4.0",
        "creativecommons.org",
        "변경 여부: none",
        "SHA256",
    ]:
        assert required in text


def test_provenance_failure_reports_file_partial_success(monkeypatch):
    result, _ = _provenance_upload(monkeypatch, failure=True)
    assert result["filename"] == "New.png"
    assert result["provenance_status"] == "failed"
    monkeypatch.setattr(photo_flow, "upload_representative_image", lambda *a, **kw: result)
    _verified(monkeypatch, width=640, height=480)
    report = photo_flow.upload_and_verify({}, {})
    assert report["status"] == "failed"
    assert report["error_code"] == "provenance_write_failed"
    assert report["filename"] == "New.png"


def test_provenance_escapes_wikitext_injection():
    provenance = {**_cc_kwargs(), "rights_holder": "{{evil}}\n[[File:other.png]]"}
    text = uploads.provenance_wikitext("{{bad}}", provenance, png())
    assert "{{" not in text and "[[" not in text


def test_wiki_permission_denial_is_reported(monkeypatch):
    def denied(*a, **kw):
        raise WikiPermissionError("no upload permission")

    monkeypatch.setattr(photo_flow, "upload_representative_image", denied)
    assert photo_flow.upload_and_verify({}, {})["error_code"] == "upload_denied"


def test_tklab_live_source_extract_is_image_specific_cc_fixture(monkeypatch):
    source = (FIXTURES / "tklab-o076.html").read_text()
    image = next(
        a
        for a in BeautifulSoup(source, "html.parser").find_all("a")
        if "View original" in a.get_text()
    )
    kwargs = {
        **_cc_kwargs(),
        "source_page_url": "https://cooling.tklab.club/tests/O076",
        "image_url": urljoin("https://cooling.tklab.club", image["href"]),
        "product_id": "fan:phanteks:t30",
    }
    row = _register(monkeypatch, kwargs, source)
    assert row["rights_status"] == "verified"
    assert row["candidate_id"].startswith("img_")
    assert "M319" in row["rights_evidence"]


def test_thermalright_fixture_has_no_unrestricted_wiki_grant(monkeypatch):
    kwargs = {
        **_cc_kwargs(),
        "rights_holder": "Thermalright",
        "reuse_basis_type": "manufacturer_media_kit",
        "source_page_url": "https://www.thermalright.com/product/axp90-x47-full/",
        "image_url": "https://www.thermalright.com/wp-content/uploads/2021/07/AXP90-X47-FULL-1.png",
        "reuse_basis": "Contains high-res product photos from multiple angles, perfect for reviews.",
    }
    row = _register(
        monkeypatch, kwargs, (FIXTURES / "thermalright.html").read_text(), png(1500, 1500)
    )
    assert (row["mime"], row["width"], row["height"]) == ("image/png", 1500, 1500)
    assert row["rights_status"] == "needs_review"


def test_additive_migration_keeps_old_approvals_unverified():
    with sqlite3.connect(settings.PLUGIN_DB_PATH) as conn:
        conn.execute(
            "CREATE TABLE image_candidates (candidate_id TEXT PRIMARY KEY, review_status TEXT)"
        )
        conn.execute("INSERT INTO image_candidates VALUES ('old', 'approved_by_user')")
    with db.connect() as conn:
        row = dict(conn.execute("SELECT * FROM image_candidates").fetchone())
    assert row["rights_status"] == "needs_review"
    assert row["reuse_basis_type"] == "unknown"


def test_rights_information_elicitation_is_optional_and_not_confirmation(monkeypatch):
    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch, _candidate_kwargs())
    fn = mcp._tool_manager._tools["review_image_candidate_rights"].fn
    unavailable = asyncio.run(fn(row["candidate_id"], _Ctx(error=MCPError(-32603, "no channel"))))
    assert unavailable["error_code"] == "rights_information_unavailable"
    details = tools.ImageRightsDetails(
        reuse_basis_type="user_owned",
        rights_holder="Alice",
        reuse_basis="Self-owned photo, SFFWiki reuse permitted",
        ownership_statement="I own the copyright and permit SFFWiki to reuse this image.",
    )
    result = asyncio.run(fn(row["candidate_id"], _Ctx(AcceptedElicitation(data=details))))
    assert result["rights_status"] == "needs_review"


def _edit(monkeypatch, *, old_photo="", conflict=False, lose_reference=False):
    _stub_tool_auth(monkeypatch)
    _verified(monkeypatch, width=640, height=480)
    old = "{{Case\n|이름=T1\n|사진=" + old_photo + "\n}}\n== 개요 ==\nT1 제품이다."
    current = PageSnapshot("T1", True, 2 if conflict else 1, "t", old, "u")
    states = [current]
    patch_tool_dependency(monkeypatch, "get_page_snapshot", lambda *a, **kw: states[-1])
    patch_tool_dependency(monkeypatch, "get_template_data", lambda _: {"params": {"사진": {}}})
    saved = []

    def update(title, text, **kw):
        assert kw["base_revision_id"] == 1
        saved.append(text)
        states.append(PageSnapshot("T1", True, 3, "t", old if lose_reference else text, "u"))
        return states[-1]

    patch_tool_dependency(monkeypatch, "update_page", update)
    result = mcp._tool_manager._tools["update_wiki_page"].fn(
        page_title="T1",
        base_revision_id=1,
        new_wikitext=old,
        representative_image_filename="Verified.png",
        template_name="Case",
    )
    return result, saved


def test_empty_photo_inserted_and_final_reference_verified(monkeypatch):
    result, saved = _edit(monkeypatch)
    assert result["saved"] and result["image_verified"]
    assert "|사진=Verified.png" in saved[0]


def test_human_photo_is_preserved(monkeypatch):
    result, saved = _edit(monkeypatch, old_photo="Human.png")
    assert result["error_code"] == "existing_image_preserved"
    assert not saved


def test_revision_conflict_prevents_representative_edit(monkeypatch):
    with pytest.raises(ValueError, match="충돌"):
        _edit(monkeypatch, conflict=True)


def test_final_read_must_reference_verified_image(monkeypatch):
    result, saved = _edit(monkeypatch, lose_reference=True)
    assert saved and not result["image_verified"]
    assert result["error_code"] == "verification_failed"


def test_update_rejects_direct_photo_url(monkeypatch):
    _stub_tool_auth(monkeypatch)
    patch_tool_dependency(
        monkeypatch,
        "get_page_snapshot",
        lambda *a, **kw: PageSnapshot("T1", True, 1, "t", "{{Case|사진=}}", "u"),
    )
    update = MagicMock()
    patch_tool_dependency(monkeypatch, "update_page", update)
    result = mcp._tool_manager._tools["update_wiki_page"].fn(
        "T1", 1, "{{Case|사진=https://maker.example/photo}}"
    )
    assert result["saved"] is False
    update.assert_not_called()


def test_mcp_annotations_advertise_external_writes():
    descriptors = {t.name: t for t in asyncio.run(mcp.list_tools())}
    for name in ["register_external_image", "upload_image_candidate"]:
        annotations = descriptors[name].annotations
        assert annotations.read_only_hint is False
        assert annotations.destructive_hint is False
        assert annotations.open_world_hint is True
    assert descriptors["update_wiki_page"].annotations.destructive_hint is True
    assert not {"confirmed", "consent", "user_approved"} & set(
        descriptors["upload_image_candidate"].input_schema["properties"]
    )


def test_temp_urls_are_not_saved_or_logged(monkeypatch):
    from app.core.redaction import mask, redact_text

    url = "https://files.oaiusercontent.com/private?sig=secret"
    with pytest.raises(ValueError, match="임시"):
        _register(monkeypatch, {**_cc_kwargs(), "image_url": url})
    assert "secret" not in str(
        mask({"image_url": url, "download_url": url, "wiki_cookies": {"s": "secret"}})
    )
    assert "private" not in redact_text('truncated {"image_url": "' + url)


def test_insufficient_upload_permission_is_classified(monkeypatch):
    import mwclient.errors

    site = MagicMock()
    site.upload.side_effect = mwclient.errors.InsufficientPermission("x.png")
    monkeypatch.setattr(uploads, "user_site", lambda _: site)
    with pytest.raises(WikiPermissionError):
        uploads.upload_representative_image(
            {"base64": "eA==", "mime": "image/png"},
            page_title="T1",
            task_id="t",
            wiki_cookies={"s": "x"},
            wiki_username="alice",
        )


def test_successful_combined_upload_description_does_not_edit_twice(monkeypatch):
    row = _register(monkeypatch)
    content = png(640, 480)
    description = uploads.provenance_wikitext("T1", row, content)
    site = MagicMock()
    site.upload.return_value = {"result": "Success", "filename": "New.png"}
    monkeypatch.setattr(uploads, "user_site", lambda _: site)
    monkeypatch.setattr(
        uploads,
        "get_page_snapshot",
        lambda *a, **kw: PageSnapshot("File:New.png", True, 1, "t", description, "u"),
    )
    edit = MagicMock()
    monkeypatch.setattr(uploads, "update_page", edit)
    result = uploads.upload_representative_image(
        {
            "base64": base64.b64encode(content).decode(),
            "mime": "image/png",
            "filename": "random.png",
        },
        page_title="T1",
        task_id="t",
        wiki_cookies={"s": "x"},
        wiki_username="alice",
        provenance=row,
    )
    assert result["upload_status"] == "uploaded"
    assert result["provenance_status"] == "written"
    assert site.upload.call_args.kwargs["filename"].startswith("T1_random_")
    edit.assert_not_called()


def test_imageinfo_failure_is_not_upload_success(monkeypatch):
    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch)
    _verified(monkeypatch, ok=False)
    monkeypatch.setattr(
        photo_flow,
        "upload_representative_image",
        lambda *a, **kw: {
            "filename": "x.png",
            "provenance_status": "written",
            "upload_status": "uploaded",
        },
    )
    result = _upload(row)
    assert result["status"] == "failed"
    assert result["error_code"] == "verification_failed"
    assert (
        candidate_store.get_image_candidate(row["candidate_id"], "alice")["wiki_filename"]
        == "x.png"
    )


def test_imageinfo_must_match_validated_image_dimensions(monkeypatch):
    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch)
    monkeypatch.setattr(
        photo_flow,
        "upload_representative_image",
        lambda *a, **kw: {
            "filename": "x.png",
            "provenance_status": "written",
            "upload_status": "uploaded",
        },
    )
    monkeypatch.setattr(
        photo_flow,
        "verify_wiki_file",
        lambda _: {
            "status": "verified",
            "filename": "x.png",
            "mime": "image/png",
            "width": 1,
            "height": 1,
        },
    )
    assert _upload(row)["error_code"] == "verification_failed"


@pytest.mark.parametrize("rights", ["needs_review", "rejected"])
def test_unverified_rights_cannot_use_old_or_model_approval(monkeypatch, rights):
    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch)
    candidate_store.update_image_candidate(
        row["candidate_id"], rights_status=rights, review_status="approved_by_user"
    )
    assert _upload(row)["error_code"] == "rights_review_required"


def test_cc_license_in_outer_footer_container_does_not_verify(monkeypatch):
    kwargs = _cc_kwargs()
    source = f'<div><div><img src="{kwargs["image_url"]}">Unlicensed photo</div><footer>TK Lab <a href="{kwargs["license_url"]}">CC BY 4.0</a></footer></div>'
    assert _register(monkeypatch, kwargs, source)["rights_status"] == "needs_review"


def test_real_tklab_webp_regression_registers_and_uploads_without_elicitation(monkeypatch):
    import json

    metadata = json.loads((FIXTURES / "tklab-m319.json").read_text())
    content = (FIXTURES / "tklab-m319-display.webp").read_bytes()
    assert hashlib.sha256(content).hexdigest() == metadata["sha256"]
    kwargs = {
        **_cc_kwargs(),
        **{
            key: metadata[key]
            for key in (
                "source_page_url",
                "image_url",
                "rights_holder",
                "license_name",
                "license_url",
            )
        },
        "product_id": "fan:phanteks:t30",
        "match_evidence": "M319 installation photograph explicitly identifies Phanteks T30 PH-F120T30",
    }
    # Byte handling is under test here; the real page's shared caption has its own test.
    product_page = f'<article><img src="{kwargs["image_url"]}" alt="T1"><p>T1</p></article>'
    row = _register(
        monkeypatch, kwargs, (FIXTURES / "tklab-o076.html").read_text(), content, product_page
    )
    assert (row["mime"], row["width"], row["height"]) == ("image/webp", 1600, 1200)
    assert row["rights_status"] == "verified"
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(
        photo_flow,
        "upload_representative_image",
        lambda *a, **kw: {
            "filename": "Phanteks_T30_hash.webp",
            "provenance_status": "written",
            "upload_status": "uploaded",
        },
    )
    monkeypatch.setattr(
        photo_flow,
        "verify_wiki_file",
        lambda _: {
            "status": "verified",
            "error_code": None,
            "filename": "Phanteks_T30_hash.webp",
            "mime": "image/webp",
            "width": 1600,
            "height": 1200,
        },
    )
    ctx = _Ctx(error=MCPError(-32603, "elicitation unsupported"))
    result = _upload(row, ctx)
    assert result["status"] == "verified" and result["provenance_status"] == "written"
    assert ctx.calls == 0


def test_namespaced_template_does_not_bypass_human_photo_preservation(monkeypatch):
    _stub_tool_auth(monkeypatch)
    _verified(monkeypatch, width=640, height=480)
    patch_tool_dependency(
        monkeypatch,
        "get_page_snapshot",
        lambda *a, **kw: PageSnapshot("T1", True, 1, "t", "{{틀:Case|사진=Human.png}}", "u"),
    )
    patch_tool_dependency(monkeypatch, "get_template_data", lambda _: {"params": {"사진": {}}})
    update = MagicMock()
    patch_tool_dependency(monkeypatch, "update_page", update)
    result = mcp._tool_manager._tools["update_wiki_page"].fn(
        "T1",
        1,
        "{{틀:Case|사진=}}",
        representative_image_filename="Verified.png",
        template_name="틀:Case",
    )
    assert result["error_code"] == "existing_image_preserved"
    update.assert_not_called()


def test_custom_template_photo_parameter_is_preserved(monkeypatch):
    _stub_tool_auth(monkeypatch)
    _verified(monkeypatch, width=640, height=480)
    patch_tool_dependency(
        monkeypatch,
        "get_page_snapshot",
        lambda *a, **kw: PageSnapshot("T1", True, 1, "t", "{{Case|제품사진=Human.png}}", "u"),
    )
    patch_tool_dependency(monkeypatch, "get_template_data", lambda _: {"params": {"제품사진": {}}})
    update = MagicMock()
    patch_tool_dependency(monkeypatch, "update_page", update)
    result = mcp._tool_manager._tools["update_wiki_page"].fn(
        "T1",
        1,
        "{{Case|제품사진=}}",
        representative_image_filename="Verified.png",
        template_name="Case",
    )
    assert result["error_code"] == "existing_image_preserved"
    update.assert_not_called()


@pytest.mark.parametrize("kind", ["manufacturer_media_kit", "explicit_permission"])
def test_nc_restriction_cannot_be_hidden_by_basis_or_clipped_quote(monkeypatch, kind):
    kwargs = {
        **_cc_kwargs(),
        "reuse_basis_type": kind,
        "license_name": "Media permission",
        "reuse_basis": "SFFWiki may reuse this image in its public product documentation.",
    }
    source = _source(kwargs, statement=kwargs["reuse_basis"] + " Non-commercial only.")
    assert _register(monkeypatch, kwargs, source)["rights_status"] == "needs_review"


def test_identical_warning_does_not_ignore_additional_restriction(monkeypatch):
    site = MagicMock()
    site.upload.return_value = {
        "result": "Warning",
        "warnings": {"nochange": {}, "was-deleted": "x.png"},
    }
    monkeypatch.setattr(uploads, "user_site", lambda _: site)
    with pytest.raises(WikiPermissionError, match="경고"):
        uploads.upload_representative_image(
            {"base64": "eA==", "mime": "image/png"},
            page_title="T1",
            task_id="t",
            wiki_cookies={"s": "x"},
            wiki_username="alice",
        )
