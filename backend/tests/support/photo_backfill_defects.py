"""Shared photo backfill defects test support."""

import app.images.backfill_manifest as photo_backfill_manifest
from tests.support.draft_publication import PRINCIPAL

TEXT = "{{CPU|이름=Intel Core i5-12400|제조사=Intel}}\n== 개요 ==\n설명이다.\n[[분류:CPU]]"


def _page(**extra):
    page = {
        "page_id": 7,
        "page_title": "Intel Core i5-12400",
        "revision_id": 3,
        "wikitext": TEXT,
        "body_hash": "hash",
        "product_id": "cpu:intel:corei512400",
        "product": {
            "manufacturer": "Intel",
            "model": "Core i5-12400",
            "model_number": "i5-12400",
        },
        "observed": {},
        "owner": PRINCIPAL.username,
        "account_id": PRINCIPAL.account_id,
        "wiki_id": PRINCIPAL.wiki_id,
    }
    page.update(extra)
    return page


def _manifest(items):
    return photo_backfill_manifest.canonical_manifest({"items": items})


def _item(page_id, title=None):
    return {
        "page_id": page_id,
        "page_title": title or f"Page {page_id}",
        "latest_revision_id": 3,
        "body_hash": "hash",
        "product_id": f"cpu:item:{page_id}",
    }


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
