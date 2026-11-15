"""Atomic draft publication claims, retry and confirmed receipts."""

from __future__ import annotations

import json
import time

import app.core.hashing as hashing
import app.storage.db as db
import app.storage.legacy as legacy_records
import app.storage.requests as requests_store
from app.core.config import settings
from app.core.errors import AppError
from app.core.principal import DraftPrincipal
from app.publication.approvals import binding, transition
from app.storage.db import transaction


def active_attempt(draft_id: str, principal: DraftPrincipal) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_publish_attempts WHERE draft_id=? AND account_id=? AND status IN ('publishing','uncertain','confirmed') ORDER BY created_at DESC LIMIT 1",
            (draft_id, principal.account_id),
        ).fetchone()
    return dict(row) if row else None


def claim(draft: dict, principal: DraftPrincipal, approval: dict) -> tuple[dict, bool]:
    from app.publication.targets import claim_target

    bound = binding(draft, principal)
    fingerprint = hashing.digest(bound)
    now = time.time()
    with db.connect() as conn:
        with transaction(conn):
            old = conn.execute(
                "SELECT * FROM draft_publish_attempts WHERE draft_id=? AND status IN ('publishing','uncertain','confirmed')",
                (draft["draft_id"],),
            ).fetchone()
            if old:
                if old["account_id"] != principal.account_id or old["binding_hash"] != fingerprint:
                    raise AppError("publication_binding_conflict")
                return dict(old), False
            claim_target(conn, principal.wiki_id, draft["page_title"], draft["draft_id"])
            taken = conn.execute(
                "UPDATE draft_approvals SET status='consumed' WHERE approval_id=? AND account_id=? AND binding_hash=? AND status='approved' AND expires_at>?",
                (approval["approval_id"], principal.account_id, fingerprint, now),
            )
            if taken.rowcount != 1:
                raise AppError("approval_expired_or_consumed")
            row = {
                "attempt_id": requests_store.new_id("pat"),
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
    with db.connect() as conn:
        with transaction(conn):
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
                    conn,
                    attempt["draft_id"],
                    "publishing",
                    correlation_id=attempt["correlation_id"],
                )
            return updated.rowcount == 1


def expire_claim(attempt: dict):
    with db.connect() as conn:
        with transaction(conn):
            conn.execute(
                "UPDATE draft_publish_attempts SET status='uncertain',error_code='publication_interrupted' WHERE attempt_id=? AND status='publishing' AND submitted_at<=?",
                (attempt["attempt_id"], time.time() - settings.PLUGIN_PUBLISH_LEASE_SEC),
            )


def fail(attempt: dict, error_code: str, uncertain: bool):
    from app.publication.targets import release_target

    with db.connect() as conn:
        with transaction(conn):
            if not uncertain:
                release_target(conn, attempt["draft_id"])
            conn.execute(
                "UPDATE draft_publish_attempts SET status=?,error_code=? WHERE attempt_id=? AND status!='confirmed'",
                ("uncertain" if uncertain else "failed", error_code, attempt["attempt_id"]),
            )
            publication = conn.execute(
                "SELECT 1 FROM publications WHERE draft_id=? AND revision_id>0",
                (attempt["draft_id"],),
            ).fetchone()
            if not publication:
                transition(
                    conn,
                    attempt["draft_id"],
                    "failed",
                    correlation_id=attempt["correlation_id"],
                    error_code=error_code,
                )


def confirm(draft: dict, attempt: dict, revision_id: int, approval_source: str) -> dict:
    from app.publication.targets import release_target

    if not isinstance(revision_id, int) or revision_id <= 0:
        raise AppError("publication_unconfirmed")
    with db.connect() as conn:
        with transaction(conn):
            current = conn.execute(
                "SELECT * FROM draft_publish_attempts WHERE attempt_id=? AND draft_id=?",
                (attempt["attempt_id"], draft["draft_id"]),
            ).fetchone()
            if not current or current["binding_hash"] != attempt["binding_hash"]:
                raise AppError("publication_binding_conflict")
            conn.execute(
                "INSERT INTO publications VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(draft_id) DO UPDATE SET revision_id=excluded.revision_id,approval_source=excluded.approval_source WHERE publications.revision_id IS NULL OR publications.revision_id<=0",
                (
                    requests_store.new_id("pub"),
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
            transition(
                conn, draft["draft_id"], "published", correlation_id=attempt["correlation_id"]
            )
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
                raise AppError("publication_binding_conflict")
            bound = json.loads(current["binding_json"])
            if bound.get("product_id") and bound.get("record_hash"):
                record = conn.execute(
                    "SELECT * FROM product_records WHERE product_id=? AND owner=?",
                    (bound["product_id"], draft["owner"]),
                ).fetchone()
                if record and legacy_records.stored_record_hash(record) == bound["record_hash"]:
                    from app.products.linking import current_infobox
                    from app.products.record import infobox_hash, normalize_record

                    normalized = normalize_record(json.loads(record["record_json"]))
                    box_hash = infobox_hash(
                        current_infobox(draft["wikitext"], normalized["template"])
                    )
                    legacy_records._remember_record(conn, record)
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
                    legacy_records._remember_record(
                        conn,
                        conn.execute(
                            "SELECT * FROM product_records WHERE product_id=? AND owner=?",
                            (bound["product_id"], draft["owner"]),
                        ).fetchone(),
                    )
            from app.storage.legacy import remember

            remember(conn, draft["draft_id"], draft["owner"], bound, revision_id)
            release_target(conn, draft["draft_id"])
    return publication
