"""Shared image rights upload test support."""

import asyncio
import base64
import json
from pathlib import Path
from unittest.mock import MagicMock

import app.images.candidates_store as candidate_store
import app.images.jobs as photo_jobs
from app.core.principal import DraftPrincipal
from app.images import candidates as images
from app.images import flow as photo_flow
from app.images import rights as image_rights
from app.images.authority import record_review
from app.integrations.http import FetchResult
from app.integrations.mediawiki import uploads
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from app.mcp_server.main import mcp
from app.storage.pipeline import connect
from tests.image_samples import png
from tests.support.mcp_tools import tool_definition
from tests.support.photo_dependencies import patch_photo_dependency
from tests.support.plugin import _stub_tool_auth
from tests.support.plugin_images import _candidate_kwargs, _verified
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
        tool_definition(mcp, "upload_image_candidate").fn(
            candidate_id=candidate["candidate_id"], page_title="T1", ctx=ctx
        )
    )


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
    result = tool_definition(mcp, "update_wiki_page").fn(
        page_title="T1",
        base_revision_id=1,
        new_wikitext=old,
        representative_image_filename="Verified.png",
        template_name="Case",
    )
    return result, saved
