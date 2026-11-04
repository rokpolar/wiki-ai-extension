"""Durable document approvals and atomic publication claims, shared across processes."""

from __future__ import annotations

import json
import time

from app.core.config import settings
from app.plugin import store
from app.plugin.principal import DraftPrincipal
from app.plugin.request_log import note

_SCHEMA = """
CREATE TABLE IF NOT EXISTS draft_owner_accounts (
    owner TEXT PRIMARY KEY, wiki_id TEXT NOT NULL, user_id INTEGER NOT NULL,
    account_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS draft_versions (
    draft_id TEXT PRIMARY KEY, parent_draft_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS draft_approvals (
    approval_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL, owner TEXT NOT NULL,
    account_id TEXT NOT NULL, binding_hash TEXT NOT NULL, binding_json TEXT NOT NULL,
    channel TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL,
    expires_at REAL NOT NULL, correlation_id TEXT, error_code TEXT
);
CREATE INDEX IF NOT EXISTS draft_approval_lookup
    ON draft_approvals(draft_id,account_id,binding_hash,created_at DESC);
CREATE TABLE IF NOT EXISTS draft_publish_attempts (
    attempt_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL, owner TEXT NOT NULL,
    account_id TEXT NOT NULL, binding_hash TEXT NOT NULL, binding_json TEXT NOT NULL,
    approval_id TEXT NOT NULL, approval_channel TEXT NOT NULL, status TEXT NOT NULL,
    created_at REAL NOT NULL, submitted_at REAL NOT NULL, revision_id INTEGER,
    error_code TEXT, correlation_id TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS draft_single_active_publication
    ON draft_publish_attempts(draft_id)
    WHERE status IN ('publishing','uncertain','confirmed');
CREATE INDEX IF NOT EXISTS draft_owner_updated ON drafts(owner,updated_at,draft_id);
CREATE INDEX IF NOT EXISTS draft_owner_created ON drafts(owner,created_at,draft_id);
CREATE INDEX IF NOT EXISTS draft_owner_title ON drafts(owner,lower(page_title),draft_id);
CREATE INDEX IF NOT EXISTS draft_account_owners
    ON draft_owner_accounts(account_id,wiki_id,user_id,owner);
"""


def initialize(conn):
    conn.executescript(_SCHEMA)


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
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not allowed_owner(conn, owner, principal):
            raise PermissionError("연결 계정과 초안 소유자가 다릅니다.")
        conn.execute(
            "INSERT OR IGNORE INTO draft_owner_accounts VALUES (?,?,?,?)",
            (owner, principal.wiki_id, principal.user_id, principal.account_id),
        )


def draft_for(principal: DraftPrincipal, draft_id: str) -> dict | None:
    with store.connect() as conn:
        row = conn.execute("SELECT owner FROM drafts WHERE draft_id=?", (draft_id,)).fetchone()
        if not row or not allowed_owner(conn, row["owner"], principal):
            return None
        owner = row["owner"]
    return store.get_draft(draft_id, owner)


def binding(draft: dict, principal: DraftPrincipal) -> dict:
    link = store.draft_product(draft["draft_id"], draft["owner"])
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
        raise ValueError("draft_not_found")
    if row["status"] == "published" and state != "published":
        raise ValueError("published_draft_immutable")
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
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_no_active_publication(conn, draft_id)
        transition(conn, draft_id, state, **fields)


def issue_request(
    draft: dict, principal: DraftPrincipal, channel: str, correlation_id: str
) -> dict:
    bind_owner(principal, draft["owner"])
    bound = binding(draft, principal)
    fingerprint = store.digest(bound)
    now = time.time()
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_no_active_publication(conn, draft["draft_id"])
        old = conn.execute(
            "SELECT * FROM draft_approvals WHERE draft_id=? AND account_id=? AND binding_hash=? AND channel=? AND status='pending' AND expires_at>? ORDER BY created_at DESC LIMIT 1",
            (draft["draft_id"], principal.account_id, fingerprint, channel, now),
        ).fetchone()
        if old:
            return dict(old)
        row = {
            "approval_id": store.new_id("apr"),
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
    with store.connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_approvals WHERE approval_id=? AND account_id=?",
            (approval_id, principal.account_id),
        ).fetchone()
    return dict(row) if row else None


def decide(approval_id: str, draft: dict, principal: DraftPrincipal, accepted: bool) -> dict:
    expected = store.digest(binding(draft, principal))
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM draft_approvals WHERE approval_id=? AND account_id=? AND draft_id=?",
            (approval_id, principal.account_id, draft["draft_id"]),
        ).fetchone()
        if not row or row["binding_hash"] != expected:
            raise ValueError("approval_binding_conflict")
        if row["expires_at"] <= time.time():
            raise ValueError("approval_expired")
        active = conn.execute(
            "SELECT status FROM draft_publish_attempts WHERE draft_id=? AND status IN ('publishing','confirmed')",
            (draft["draft_id"],),
        ).fetchone()
        if active:
            raise ValueError("publication_in_progress")
        desired = "approved" if accepted else "rejected"
        if row["status"] == desired:
            return dict(row)
        if row["status"] not in {"pending", "approved"}:
            raise ValueError("approval_not_pending")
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
    with store.connect() as conn:
        conn.execute(
            "UPDATE draft_approvals SET status='unavailable',error_code=? WHERE approval_id=? AND status='pending'",
            (code, approval_id),
        )


def approval_status(draft: dict, principal: DraftPrincipal) -> dict:
    fingerprint = store.digest(binding(draft, principal))
    with store.connect() as conn:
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
    fingerprint = store.digest(binding(draft, principal))
    with store.connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_approvals WHERE draft_id=? AND account_id=? AND binding_hash=? AND status='approved' AND expires_at>? ORDER BY created_at DESC LIMIT 1",
            (draft["draft_id"], principal.account_id, fingerprint, time.time()),
        ).fetchone()
    return dict(row) if row else None


def active_attempt(draft_id: str, principal: DraftPrincipal) -> dict | None:
    with store.connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_publish_attempts WHERE draft_id=? AND account_id=? AND status IN ('publishing','uncertain','confirmed') ORDER BY created_at DESC LIMIT 1",
            (draft_id, principal.account_id),
        ).fetchone()
    return dict(row) if row else None


def claim(draft: dict, principal: DraftPrincipal, approval: dict) -> tuple[dict, bool]:
    from app.plugin.document_store import claim_target

    bound = binding(draft, principal)
    fingerprint = store.digest(bound)
    now = time.time()
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = conn.execute(
            "SELECT * FROM draft_publish_attempts WHERE draft_id=? AND status IN ('publishing','uncertain','confirmed')",
            (draft["draft_id"],),
        ).fetchone()
        if old:
            if old["account_id"] != principal.account_id or old["binding_hash"] != fingerprint:
                raise ValueError("publication_binding_conflict")
            return dict(old), False
        claim_target(conn, principal.wiki_id, draft["page_title"], draft["draft_id"])
        taken = conn.execute(
            "UPDATE draft_approvals SET status='consumed' WHERE approval_id=? AND account_id=? AND binding_hash=? AND status='approved' AND expires_at>?",
            (approval["approval_id"], principal.account_id, fingerprint, now),
        )
        if taken.rowcount != 1:
            raise ValueError("approval_expired_or_consumed")
        row = {
            "attempt_id": store.new_id("pat"),
            "draft_id": draft["draft_id"],
            "owner": draft["owner"],
            "account_id": principal.account_id,
            "binding_hash": fingerprint,
            "binding_json": json.dumps(bound),
            "approval_id": approval["approval_id"],
            "approval_channel": approval["channel"],
            "status": "publishing",
            "created_at": now,
            "submitted_at": now,
            "revision_id": None,
            "error_code": None,
            "correlation_id": approval["correlation_id"],
        }
        conn.execute(
            "INSERT INTO draft_publish_attempts VALUES (:attempt_id,:draft_id,:owner,:account_id,:binding_hash,:binding_json,:approval_id,:approval_channel,:status,:created_at,:submitted_at,:revision_id,:error_code,:correlation_id)",
            row,
        )
        transition(conn, draft["draft_id"], "publishing", correlation_id=row["correlation_id"])
    return row, True


def retry_uncertain(attempt: dict, approval: dict | None = None) -> bool:
    now = time.time()
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT * FROM draft_publish_attempts WHERE attempt_id=? AND status='uncertain' AND submitted_at<=?",
            (attempt["attempt_id"], now - settings.PLUGIN_PUBLISH_RETRY_GRACE_SEC),
        ).fetchone()
        if not current:
            return False
        if approval:
            taken = conn.execute(
                "UPDATE draft_approvals SET status='consumed' WHERE approval_id=? AND account_id=? AND binding_hash=? AND status='approved' AND expires_at>?",
                (approval["approval_id"], attempt["account_id"], attempt["binding_hash"], now),
            )
            if taken.rowcount != 1:
                return False
            conn.execute(
                "UPDATE draft_publish_attempts SET approval_id=?,approval_channel=?,correlation_id=? WHERE attempt_id=?",
                (
                    approval["approval_id"],
                    approval["channel"],
                    approval["correlation_id"],
                    attempt["attempt_id"],
                ),
            )
        updated = conn.execute(
            "UPDATE draft_publish_attempts SET status='publishing',submitted_at=? WHERE attempt_id=? AND status='uncertain' AND submitted_at<=? AND EXISTS (SELECT 1 FROM draft_approvals WHERE approval_id=draft_publish_attempts.approval_id AND expires_at>?)",
            (now, attempt["attempt_id"], now - settings.PLUGIN_PUBLISH_RETRY_GRACE_SEC, now),
        )
        if updated.rowcount:
            transition(
                conn, attempt["draft_id"], "publishing", correlation_id=attempt["correlation_id"]
            )
        return updated.rowcount == 1


def expire_claim(attempt: dict):
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE draft_publish_attempts SET status='uncertain',error_code='publication_interrupted' WHERE attempt_id=? AND status='publishing' AND submitted_at<=?",
            (attempt["attempt_id"], time.time() - settings.PLUGIN_PUBLISH_LEASE_SEC),
        )


def fail(attempt: dict, error_code: str, uncertain: bool):
    from app.plugin.document_store import release_target

    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not uncertain:
            release_target(conn, attempt["draft_id"])
        conn.execute(
            "UPDATE draft_publish_attempts SET status=?,error_code=? WHERE attempt_id=? AND status!='confirmed'",
            ("uncertain" if uncertain else "failed", error_code, attempt["attempt_id"]),
        )
        publication = conn.execute(
            "SELECT 1 FROM publications WHERE draft_id=? AND revision_id>0", (attempt["draft_id"],)
        ).fetchone()
        if not publication and not uncertain:
            transition(
                conn,
                attempt["draft_id"],
                "failed",
                correlation_id=attempt["correlation_id"],
                error_code=error_code,
            )


def confirm(draft: dict, attempt: dict, revision_id: int, approval_source: str) -> dict:
    from app.plugin.document_store import release_target

    if not isinstance(revision_id, int) or revision_id <= 0:
        raise ValueError("publication_unconfirmed")
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT * FROM draft_publish_attempts WHERE attempt_id=? AND draft_id=?",
            (attempt["attempt_id"], draft["draft_id"]),
        ).fetchone()
        if not current or current["binding_hash"] != attempt["binding_hash"]:
            raise ValueError("publication_binding_conflict")
        conn.execute(
            "INSERT INTO publications VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(draft_id) DO UPDATE SET revision_id=excluded.revision_id,approval_source=excluded.approval_source WHERE publications.revision_id IS NULL OR publications.revision_id<=0",
            (
                store.new_id("pub"),
                draft["draft_id"],
                draft["owner"],
                draft["page_title"],
                draft["content_hash"],
                revision_id,
                approval_source,
                time.time(),
            ),
        )
        conn.execute(
            "UPDATE draft_publish_attempts SET status='confirmed',revision_id=?,error_code=NULL WHERE attempt_id=?",
            (revision_id, attempt["attempt_id"]),
        )
        transition(conn, draft["draft_id"], "published", correlation_id=attempt["correlation_id"])
        conn.execute(
            "UPDATE drafts SET published_revision_id=? WHERE draft_id=?",
            (revision_id, draft["draft_id"]),
        )
        publication = dict(
            conn.execute(
                "SELECT * FROM publications WHERE draft_id=?", (draft["draft_id"],)
            ).fetchone()
        )
        if (
            publication["revision_id"] != revision_id
            or publication["content_hash"] != draft["content_hash"]
        ):
            raise ValueError("publication_binding_conflict")
        bound = json.loads(current["binding_json"])
        if bound.get("product_id") and bound.get("record_hash"):
            record = conn.execute(
                "SELECT * FROM product_records WHERE product_id=? AND owner=?",
                (bound["product_id"], draft["owner"]),
            ).fetchone()
            if record and store._stored_hash(record) == bound["record_hash"]:
                from app.products.linking import current_infobox
                from app.products.record import infobox_hash, normalize_record

                normalized = normalize_record(json.loads(record["record_json"]))
                box_hash = infobox_hash(current_infobox(draft["wikitext"], normalized["template"]))
                store._remember_record(conn, record)
                conn.execute(
                    "UPDATE product_records SET wiki_title=?,wiki_revision_id=?,infobox_hash=?,updated_at=? WHERE product_id=? AND owner=?",
                    (
                        draft["page_title"],
                        revision_id,
                        box_hash,
                        time.time(),
                        bound["product_id"],
                        draft["owner"],
                    ),
                )
                store._remember_record(
                    conn,
                    conn.execute(
                        "SELECT * FROM product_records WHERE product_id=? AND owner=?",
                        (bound["product_id"], draft["owner"]),
                    ).fetchone(),
                )
        from app.plugin.publication_history import remember

        remember(conn, draft["draft_id"], draft["owner"], bound, revision_id)
        release_target(conn, draft["draft_id"])
    return publication
