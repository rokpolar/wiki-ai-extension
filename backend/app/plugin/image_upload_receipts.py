"""Durable upload intent for direct MCP candidates; uncertain writes recover before replay."""

import hashlib
import json
import secrets
import time

from app.storage.pipeline import connect


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS image_upload_receipts (
        scope TEXT PRIMARY KEY, owner TEXT NOT NULL, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL, sha256 TEXT NOT NULL, page_title TEXT NOT NULL,
        state TEXT NOT NULL, token TEXT NOT NULL, lease_until REAL NOT NULL,
        result_json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
    )""")


def upload_once(principal, candidate, page_title, *, upload, recover, verify):
    scope = hashlib.sha256(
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
        ).encode()
    ).hexdigest()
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
    try:
        if prior:
            old = json.loads(prior["result_json"])
            name = old.get("filename") or ""
            result = (
                verify(name, candidate["sha256"])
                if name and old.get("status") == "verified"
                else None
            )
            result = result or recover(candidate)
            if not result or not result.get("filename"):
                result = {"status": "failed", "error_code": "upload_outcome_unknown"}
            else:
                confirmed = verify(result["filename"], candidate["sha256"])
                result = {
                    **result,
                    **(confirmed or {}),
                    "status": "verified" if confirmed else "failed",
                    "error_code": None if confirmed else "file_hash_mismatch",
                }
        else:
            result = upload()
            if result.get("status") == "verified" and result.get("filename"):
                confirmed = verify(result["filename"], candidate["sha256"])
                if not confirmed:
                    result = {**result, "status": "failed", "error_code": "file_hash_mismatch"}
    except PermissionError:
        result = {"status": "failed", "error_code": "image_admin_approval_required"}
    except (OSError, TimeoutError, ConnectionError):
        result = {"status": "failed", "error_code": "upload_outcome_unknown"}
    with connect() as conn:
        updated = conn.execute(
            "UPDATE image_upload_receipts SET state=?,result_json=?,lease_until=0,updated_at=? WHERE scope=? AND token=?",
            (
                result.get("status") or "failed",
                json.dumps(result, ensure_ascii=False),
                time.time(),
                scope,
                token,
            ),
        )
        if not updated.rowcount:
            raise ValueError("image_upload_lease_lost")
    return result
