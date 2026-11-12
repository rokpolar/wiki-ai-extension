"""Durable idempotency requests and opaque IDs."""

from __future__ import annotations

import json
import uuid

from app.core.errors import AppError
from app.storage.db import connect, transaction


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _retry(conn, owner, action, key, fingerprint):
    if not key:
        return None
    row = conn.execute(
        "SELECT * FROM pipeline_requests WHERE owner=? AND action=? AND request_key=?",
        (owner, action, key),
    ).fetchone()
    if not row:
        return None
    if row["fingerprint"] != fingerprint:
        raise AppError("idempotency_conflict")
    return {**json.loads(row["response_json"]), "already": True}


def _remember_request(conn, owner, action, key, fingerprint, result):
    if key:
        conn.execute(
            "INSERT INTO pipeline_requests VALUES (?,?,?,?,?)",
            (owner, action, key, fingerprint, json.dumps(result, ensure_ascii=False)),
        )


def request_checkpoint(owner, action, key, fingerprint, response=None):
    if not key:
        return None
    with connect() as conn:
        with transaction(conn):
            previous = _retry(conn, owner, action, key, fingerprint)
            if previous:
                return previous
            if response is not None:
                _remember_request(conn, owner, action, key, fingerprint, response)
    return None
