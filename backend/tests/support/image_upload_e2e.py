"""Shared image upload e2e test support."""

import asyncio
import hashlib
import io
import json
import time
from types import SimpleNamespace

from PIL import Image

import app.images.backfill_apply as photo_backfill_apply
import app.images.backfill_manifest as photo_backfill_manifest
import app.images.candidates_store as candidate_store
import app.images.jobs as photo_jobs
import app.images.judgment as photo_judgment
import app.images.photo_field as photo_photo_field
import app.images.upload as photo_upload
from app.core.principal import DraftPrincipal
from app.images import candidates as images
from app.images import flow as photo_flow
from app.images import rights as image_rights
from app.images.authority import record_review
from app.integrations.http import FetchResult
from app.integrations.mediawiki import uploads
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from app.storage.db import connect
from tests.image_samples import png
from tests.support.fake_wiki import make_support_image_upload_e2e_mockwiki
from tests.support.legacy_mcp import mcp
from tests.support.mcp_tools import tool_definition
from tests.support.photo_dependencies import patch_photo_dependency
from tests.support.plugin import _stub_tool_auth

P = DraftPrincipal("alice", "test-wiki", 1, "test-account")


ADMIN = SimpleNamespace(username="alice", is_admin=True)


PRODUCT = "psu:maker:u750"


SOURCE = "https://maker.example/u750"


URL = "https://cdn.example/u750.png"


LICENSE = "https://creativecommons.org/licenses/by/4.0/"


HTML = f'<article><img src="{URL}" alt="U-750"><p>U-750 Photo by Maker</p><a href="{LICENSE}">CC BY 4.0</a></article>'


TEXT = "{{PSU|이름=U-750|제조사=Maker|사진=}}\n== 개요 ==\n원래 본문이다.\n[[분류:PSU]]"


MockWiki = make_support_image_upload_e2e_mockwiki(
    Image,
    PageSnapshot,
    TEXT,
    WikiApiError,
    WikiUnavailableError,
    hashlib,
    io,
    photo_photo_field,
    png,
)


def setup_image_pipeline(monkeypatch):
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
        jid = photo_jobs.insert_job_row(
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
            tool_definition(mcp, "upload_image_candidate").fn(row["candidate_id"], "Maker U-750")
        )

    def apply(name, *, resume=False):
        observed = photo_judgment.parse_html_observation(
            original["html"], SOURCE, {"model_number": "U-750"}
        )
        photo_judgment.validate_observation(observed, images.fetch_external_image)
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


def _candidate(p):
    return candidate_store.get_image_candidate(p.row["candidate_id"], "alice")


def _hold_upload_lease():
    with connect() as conn:
        conn.execute("UPDATE image_upload_receipts SET lease_until=?", (time.time() + 300,))


def _release_upload_lease():
    with connect() as conn:
        conn.execute("UPDATE image_upload_receipts SET lease_until=0")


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
