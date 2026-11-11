"""Durable upload intent for direct MCP candidates; uncertain writes recover before replay."""

import json
import logging
import secrets
import time

from app.core.hashing import sha256_text
from app.integrations.mediawiki.uploads import PROVENANCE_ERRORS
from app.plugin import store
from app.storage.pipeline import connect

logger = logging.getLogger(__name__)


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS image_upload_receipts (
        scope TEXT PRIMARY KEY, owner TEXT NOT NULL, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL, sha256 TEXT NOT NULL, page_title TEXT NOT NULL,
        state TEXT NOT NULL, token TEXT NOT NULL, lease_until REAL NOT NULL,
        result_json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
    )""")


def _scope(principal, candidate, page_title):
    return sha256_text(
        json.dumps(
            [
                principal.username,
                principal.account_id,
                principal.wiki_id,
                candidate["candidate_id"],
                candidate["sha256"],
                page_title,
            ],
            ensure_ascii=False,
        )
    )


def record_unless_running(principal, candidate, page_title, state, **details):
    """A live lease owns the candidate's state; details alone may still be recorded."""
    scope = _scope(principal, candidate, page_title)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT lease_until FROM image_upload_receipts WHERE scope=?", (scope,)
        ).fetchone()
        running = bool(row and row["lease_until"] > time.time())
        store.write_image_candidate(
            conn, candidate["candidate_id"], **details, **({} if running else state)
        )


def upload_once(principal, candidate, page_title, *, upload, recover, verify, provenance, commit):
    """Run one owned attempt. `commit` writes the caller's rows with the receipt, under its token."""
    scope = _scope(principal, candidate, page_title)
    now, token = time.time(), secrets.token_hex(24)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = conn.execute(
            "SELECT * FROM image_upload_receipts WHERE scope=?", (scope,)
        ).fetchone()
        if prior and prior["lease_until"] > now:
            return {"status": "failed", "error_code": "image_upload_already_running"}
        if prior:
            conn.execute(
                "UPDATE image_upload_receipts SET token=?,lease_until=?,updated_at=? WHERE scope=?",
                (token, now + 300, now, scope),
            )
        else:
            conn.execute(
                "INSERT INTO image_upload_receipts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    principal.username,
                    principal.account_id,
                    principal.wiki_id,
                    candidate["candidate_id"],
                    candidate["sha256"],
                    page_title,
                    "pending",
                    token,
                    now + 300,
                    "{}",
                    now,
                    now,
                ),
            )

    def upload_checked():
        uploaded = upload()
        if uploaded.get("status") == "verified" and uploaded.get("filename"):
            if not verify(uploaded["filename"], candidate["sha256"]):
                return {**uploaded, "status": "failed", "error_code": "file_hash_mismatch"}
        return uploaded

    def recorded(found):
        # Matching bytes prove the file, not the public source and licence record.
        state = provenance(found["filename"])
        if state == "written":
            return {**found, "provenance_status": state, "status": "verified", "error_code": None}
        return {
            **found,
            "provenance_status": state,
            "status": "failed",
            "error_code": PROVENANCE_ERRORS[state],
        }

    try:
        if prior:
            old = json.loads(prior["result_json"])
            name = old.get("filename") or ""
            proven = verify(name, candidate["sha256"]) if name else None
            if proven:
                result = recorded({**old, **proven})
            else:
                result = recover(candidate)
                if result and result.get("absent"):
                    # A complete byte search found no remote write, so replay cannot duplicate one.
                    result = upload_checked()
                elif not result or not result.get("filename"):
                    code = (result or {}).get("error_code") or "upload_outcome_unknown"
                    result = {"status": "failed", "error_code": code}
                else:
                    proven = verify(result["filename"], candidate["sha256"])
                    result = (
                        recorded({**result, **proven})
                        if proven
                        else {**result, "status": "failed", "error_code": "file_hash_mismatch"}
                    )
        else:
            result = upload_checked()
    except PermissionError as exc:
        result = {
            "status": "failed",
            "error_code": getattr(exc, "code", "image_admin_approval_required"),
        }
    except Exception:
        # Any failure may follow a remote write. Release the lease so recovery can decide.
        logger.exception("Image upload outcome is unknown")
        result = {"status": "failed", "error_code": "upload_outcome_unknown"}
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = time.time()
        updated = conn.execute(
            "UPDATE image_upload_receipts SET state=?,result_json=?,lease_until=0,updated_at=? WHERE scope=? AND token=? AND lease_until>=?",
            (
                result.get("status") or "failed",
                json.dumps(result, ensure_ascii=False),
                now,
                scope,
                token,
                now,
            ),
        )
        if not updated.rowcount:
            raise ValueError("image_upload_lease_lost")
        # Releasing the lease and the owner's result are one state change.
        commit(conn, result)
    return result
