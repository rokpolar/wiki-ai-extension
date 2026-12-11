import json
import sqlite3
import time

import pytest

import app.images.candidates_store as candidate_store
import app.storage.db as db
from app.core.principal import DraftPrincipal
from app.images.authority import audit_reviews, current_review, record_review, require_approved
from app.mcp_server.context import WikiSession
from tests.support.mcp_tools import tool_definition

P = DraftPrincipal("alice", "wiki-a", 1, "account-a")
ADMIN = WikiSession(username="alice", wiki_cookies={}, is_admin=True)


def candidate(**changes):
    saved = candidate_store.save_image_candidate(
        {
            "owner": "alice",
            "account_id": "account-a",
            "wiki_id": "wiki-a",
            "product_id": "psu:maker:750",
            "image_url": "https://cdn.example/a.png",
            "source_page_url": "https://maker.example/a",
            "match_evidence": "SKU-750",
            "rights_holder": "Maker",
            "reuse_basis": "CC BY 4.0",
            "rights_status": "verified",
            "match_status": "verified",
            "review_status": "pending_review",
            "status": "validated",
            "sha256": "a" * 64,
            **changes,
        }
    )

    return candidate_store.get_image_candidate(saved["candidate_id"], "alice")


def approve(row, **kwargs):
    return record_review(
        ADMIN, P, row["candidate_id"], decision="approved", reason="Evidence inspected", **kwargs
    )


def test_review_is_admin_only_and_account_scoped():
    row = candidate()
    with pytest.raises(PermissionError):
        record_review(
            WikiSession(username="alice", wiki_cookies={}),
            P,
            row["candidate_id"],
            decision="approved",
            reason="claim",
        )
    with pytest.raises(PermissionError):
        record_review(
            ADMIN,
            DraftPrincipal("alice", "other", 1, "account-a"),
            row["candidate_id"],
            decision="approved",
            reason="claim",
        )
    with pytest.raises(PermissionError):
        require_approved(P, row)
    approve(row)
    assert require_approved(P, row)


def test_hash_product_source_and_revocation_invalidate_approval():
    row = candidate()
    approve(row)
    for key, value in [
        ("sha256", "b" * 64),
        ("product_id", "other"),
        ("source_page_url", "https://other.example/a"),
    ]:
        assert current_review(P, {**row, key: value}) is None
    record_review(ADMIN, P, row["candidate_id"], decision="revoked", reason="Permission withdrawn")
    assert current_review(P, row) is None
    assert [e["decision"] for e in audit_reviews(P, row["candidate_id"])] == ["approved", "revoked"]
    with db.connect() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM image_authority_events")


def written(row):
    return {
        "kind": "explicit_permission",
        "document_id": "private:document-7",
        "rights_holder": "Maker",
        "grantor": "Rights administrator",
        "permission_date": "2026-11-03",
        "image_sha256": row["sha256"],
        "purpose": "SFFWiki representative photograph",
        "redistribution": True,
        "modification": True,
        "attribution": "Photo by Maker",
        "withdrawal_terms": "Written revocation",
        "expires_at": time.time() + 3600,
    }


def test_written_grant_is_hash_bound_expiring_and_private(monkeypatch):
    row = candidate(rights_status="needs_review")
    proof = written(row)
    approve(row, evidence=proof)
    assert "private:document-7" not in json.dumps(audit_reviews(P, row["candidate_id"]))
    assert (
        candidate_store.get_image_candidate(row["candidate_id"], "alice")["rights_status"]
        == "verified"
    )
    monkeypatch.setattr("app.images.authority.time.time", lambda: proof["expires_at"] + 1)
    assert current_review(P, row) is None


@pytest.mark.parametrize(
    "change",
    [
        {"document_id": ""},
        {"image_sha256": "b" * 64},
        {"redistribution": False},
        {"modification": False},
        {"raw_email": "secret"},
    ],
)
def test_claims_incomplete_or_incompatible_permissions_cannot_approve(change):
    row = candidate(rights_status="needs_review")
    with pytest.raises(ValueError):
        approve(row, evidence={**written(row), **change})


def test_unbound_legacy_candidate_cannot_be_approved():
    row = candidate(account_id="", wiki_id="")
    with pytest.raises(PermissionError):
        approve(row)


def test_live_rights_change_requires_a_new_review(monkeypatch):
    from app.images.authority import validate_use

    row = candidate(rights_evidence="old image grant")
    approve(row)
    monkeypatch.setattr(
        "app.images.rights.assess_rights",
        lambda row: {"rights_status": "verified", "rights_evidence": "different grant"},
    )
    with pytest.raises(PermissionError, match="image_rights_changed"):
        validate_use(P, row)


def test_new_upload_proceeds_without_admin_review_unless_revoked(monkeypatch):
    import asyncio

    from app.images import flow as photo_flow
    from tests.support.image_rights_upload import _register, _verified
    from tests.support.legacy_mcp import mcp
    from tests.support.plugin import _stub_tool_auth

    _stub_tool_auth(monkeypatch)
    row = _register(monkeypatch)
    candidate_store.update_image_candidate(row["candidate_id"], match_status="verified")
    _verified(monkeypatch, width=640, height=480)
    monkeypatch.setattr(
        photo_flow,
        "upload_representative_image",
        lambda *a, **kw: {
            "filename": "T1_hash.png",
            "upload_status": "uploaded",
            "provenance_status": "written",
        },
    )
    result = asyncio.run(
        tool_definition(mcp, "upload_image_candidate").fn(
            candidate_id=row["candidate_id"], page_title="T1"
        )
    )
    assert result["status"] == "verified"

    from app.mcp_server import context

    revoked = _register(monkeypatch)
    principal = context._draft_principal(context._write_session())
    record_review(ADMIN, principal, revoked["candidate_id"], decision="revoked", reason="Withdrawn")
    blocked = asyncio.run(
        tool_definition(mcp, "upload_image_candidate").fn(
            candidate_id=revoked["candidate_id"], page_title="T1"
        )
    )
    assert blocked["error_code"] == "image_admin_approval_required"


def test_new_license_conditions_cannot_reuse_an_old_administrator_approval():
    row = candidate(
        license_url="https://creativecommons.org/licenses/by/4.0/", rights_evidence="CC BY grant"
    )
    approve(row)
    assert current_review(P, row)
    assert (
        current_review(P, {**row, "license_url": "https://creativecommons.org/licenses/by-sa/4.0/"})
        is None
    )
    assert current_review(P, {**row, "rights_evidence": "New licence terms"}) is None
