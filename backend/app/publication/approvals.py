"""Durable document approvals and atomic publication claims, shared across processes."""

from __future__ import annotations

import json
import time

import app.core.hashing as hashing
import app.storage.db as db
import app.storage.draft_rows as draft_rows
import app.storage.requests as requests_store
from app.core.config import settings
from app.core.errors import AppError
from app.core.principal import DraftPrincipal
from app.core.request_context import note
from app.storage.db import transaction
from app.storage.schema import initialize_group


def initialize(conn):
    initialize_group(conn, "publication")


def allowed_owner(conn, owner: str, principal: DraftPrincipal) -> bool:
    bound = conn.execute(
        "SELECT account_id,wiki_id,user_id FROM draft_owner_accounts WHERE owner=?", (owner,)
    ).fetchone()
    return (
        (
            bound["account_id"] == principal.account_id
            and bound["wiki_id"] == principal.wiki_id
            and bound["user_id"] == principal.user_id
        )
        if bound
        else owner == principal.username
    )


def bind_owner(principal: DraftPrincipal, owner: str | None = None):
    owner = owner or principal.username
    with db.connect() as conn:
        with transaction(conn):
            if not allowed_owner(conn, owner, principal):
                raise PermissionError("연결 계정과 초안 소유자가 다릅니다.")
            conn.execute(
                "INSERT OR IGNORE INTO draft_owner_accounts VALUES (?,?,?,?)",
                (owner, principal.wiki_id, principal.user_id, principal.account_id),
            )


def draft_for(principal: DraftPrincipal, draft_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT owner FROM drafts WHERE draft_id=?", (draft_id,)).fetchone()
        if not row or not allowed_owner(conn, row["owner"], principal):
            return None
        owner = row["owner"]
    return draft_rows.get_draft(draft_id, owner)


def binding(draft: dict, principal: DraftPrincipal) -> dict:
    link = draft_rows.draft_product(draft["draft_id"], draft["owner"])
    return binding_for_link(draft, principal, link)


def binding_for_link(draft: dict, principal: DraftPrincipal, link: dict | None) -> dict:
    """Format an owned link already read by the caller; publication uses binding()."""
    return {
        "account_id": principal.account_id,
        "wiki_id": principal.wiki_id,
        "user_id": principal.user_id,
        "draft_id": draft["draft_id"],
        "content_hash": draft["content_hash"],
        "product_id": link["product_id"] if link else None,
        "record_hash": link["record_hash"] if link else None,
        "page_title": draft["page_title"],
        "mode": draft["mode"],
        "base_revision_id": draft["base_revision_id"],
        "policy_version": draft["policy_version"],
        "schema_version": draft["schema_version"],
    }


def transition(conn, draft_id: str, state: str, *, correlation_id=None, error_code=None):
    row = conn.execute("SELECT status FROM drafts WHERE draft_id=?", (draft_id,)).fetchone()
    if not row:
        raise AppError("draft_not_found")
    if row["status"] == "published" and state != "published":
        raise AppError("published_draft_immutable")
    conn.execute(
        "UPDATE drafts SET status=?,updated_at=? WHERE draft_id=?", (state, time.time(), draft_id)
    )
    note(
        "draft_state_changed",
        draft_id=draft_id,
        before=row["status"],
        after=state,
        correlation_id=correlation_id,
        error_code=error_code,
    )


class PublicationAdvanced(ValueError):
    """A concurrent publisher owns the state; approval fallback must not overwrite it."""


def _require_no_active_publication(conn, draft_id):
    row = conn.execute("SELECT status FROM drafts WHERE draft_id=?", (draft_id,)).fetchone()
    active = conn.execute(
        "SELECT 1 FROM draft_publish_attempts WHERE draft_id=? AND status IN ('publishing','confirmed')",
        (draft_id,),
    ).fetchone()
    if active or row and row["status"] == "published":
        raise PublicationAdvanced("publication_in_progress")


def set_state(draft_id: str, state: str, **fields):
    with db.connect() as conn:
        with transaction(conn):
            _require_no_active_publication(conn, draft_id)
            transition(conn, draft_id, state, **fields)


def issue_request(
    draft: dict, principal: DraftPrincipal, channel: str, correlation_id: str
) -> dict:
    bind_owner(principal, draft["owner"])
    bound = binding(draft, principal)
    fingerprint = hashing.digest(bound)
    now = time.time()
    with db.connect() as conn:
        with transaction(conn):
            _require_no_active_publication(conn, draft["draft_id"])
            old = conn.execute(
                "SELECT * FROM draft_approvals WHERE draft_id=? AND account_id=? AND binding_hash=? AND channel=? AND status='pending' AND expires_at>? ORDER BY created_at DESC LIMIT 1",
                (draft["draft_id"], principal.account_id, fingerprint, channel, now),
            ).fetchone()
            if old:
                return dict(old)
            row = {
                "approval_id": requests_store.new_id("apr"),
                "draft_id": draft["draft_id"],
                "owner": draft["owner"],
                "account_id": principal.account_id,
                "binding_hash": fingerprint,
                "binding_json": json.dumps(bound),
                "channel": channel,
                "status": "pending",
                "created_at": now,
                "expires_at": now + settings.PLUGIN_APPROVAL_TTL_SEC,
                "correlation_id": correlation_id,
                "error_code": None,
            }
            conn.execute(
                "INSERT INTO draft_approvals VALUES (:approval_id,:draft_id,:owner,:account_id,:binding_hash,:binding_json,:channel,:status,:created_at,:expires_at,:correlation_id,:error_code)",
                row,
            )
            return row


def request_for(approval_id: str, principal: DraftPrincipal) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_approvals WHERE approval_id=? AND account_id=?",
            (approval_id, principal.account_id),
        ).fetchone()
    return dict(row) if row else None


def decide(approval_id: str, draft: dict, principal: DraftPrincipal, accepted: bool) -> dict:
    expected = hashing.digest(binding(draft, principal))
    with db.connect() as conn:
        with transaction(conn):
            row = conn.execute(
                "SELECT * FROM draft_approvals WHERE approval_id=? AND account_id=? AND draft_id=?",
                (approval_id, principal.account_id, draft["draft_id"]),
            ).fetchone()
            if not row or row["binding_hash"] != expected:
                raise AppError("approval_binding_conflict")
            if row["expires_at"] <= time.time():
                raise AppError("approval_expired")
            active = conn.execute(
                "SELECT status FROM draft_publish_attempts WHERE draft_id=? AND status IN ('publishing','confirmed')",
                (draft["draft_id"],),
            ).fetchone()
            if active:
                raise AppError("publication_in_progress")
            desired = "approved" if accepted else "rejected"
            if row["status"] == desired:
                return dict(row)
            if row["status"] not in {"pending", "approved"}:
                raise AppError("approval_not_pending")
            conn.execute(
                "UPDATE draft_approvals SET status=? WHERE approval_id=?", (desired, approval_id)
            )
            conn.execute(
                "UPDATE draft_approvals SET status='revoked' WHERE draft_id=? AND account_id=? AND approval_id!=? AND status IN ('pending','approved')",
                (draft["draft_id"], principal.account_id, approval_id),
            )
            transition(
                conn,
                draft["draft_id"],
                "preview_verified" if accepted else "approval_rejected",
                correlation_id=row["correlation_id"],
            )
            return {**dict(row), "status": desired}


def unavailable(approval_id: str, code: str):
    with db.connect() as conn:
        conn.execute(
            "UPDATE draft_approvals SET status='unavailable',error_code=? WHERE approval_id=? AND status='pending'",
            (code, approval_id),
        )


def approval_status(draft: dict, principal: DraftPrincipal) -> dict:
    fingerprint = hashing.digest(binding(draft, principal))
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_approvals WHERE draft_id=? AND account_id=? AND binding_hash=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
            (draft["draft_id"], principal.account_id, fingerprint),
        ).fetchone()
    return approval_view(draft, row)


def approval_view(draft: dict, row) -> dict:
    """Pure formatting shared by individual and batched approval reads."""
    if not row:
        return {
            "status": "legacy_unknown" if draft["status"] == "awaiting_approval" else "required",
            "channel": None,
            "expires_at": None,
        }
    status = row["status"]
    if row["expires_at"] <= time.time() and status in {"pending", "approved"}:
        status = "expired"
    return {"status": status, "channel": row["channel"], "expires_at": row["expires_at"]}


def approved_request(draft: dict, principal: DraftPrincipal) -> dict | None:
    fingerprint = hashing.digest(binding(draft, principal))
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_approvals WHERE draft_id=? AND account_id=? AND binding_hash=? AND status='approved' AND expires_at>? ORDER BY created_at DESC LIMIT 1",
            (draft["draft_id"], principal.account_id, fingerprint, time.time()),
        ).fetchone()
    return dict(row) if row else None
