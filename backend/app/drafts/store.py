"""Private draft versions and completion checkpoints."""

from __future__ import annotations

import json
import time
from typing import cast

from app.core.errors import AppError
from app.core.hashing import digest
from app.products import identity_aliases
from app.storage.db import connect, transaction
from app.storage.draft_rows import get_draft
from app.storage.legacy import stored_record_hash
from app.storage.requests import _remember_request, _retry, new_id


def save_draft(
    row: dict,
    *,
    product_id: str = "",
    record_hash: str = "",
    idempotency_key: str = "",
    source_draft_id: str = "",
    expected_content_hash: str = "",
) -> dict:
    now = time.time()
    owner = row["owner"]
    fingerprint_input = {**row, "product_id": product_id, "record_hash": record_hash}
    if source_draft_id:
        fingerprint_input["source_draft_id"] = source_draft_id
    fingerprint = digest(fingerprint_input)
    with connect() as conn:
        with transaction(conn):
            if product_id and identity_aliases.resolve(conn, owner, product_id) != product_id:
                raise AppError("legacy_product_id_read_only")
            if source_draft_id:
                parent = conn.execute(
                    "SELECT * FROM drafts WHERE draft_id=? AND owner=?", (source_draft_id, owner)
                ).fetchone()
                if not parent or parent["content_hash"] != expected_content_hash:
                    raise AppError("draft_version_conflict")
                if parent["page_title"] != row["page_title"] or (
                    parent["mode"] != row["mode"] and parent["status"] != "published"
                ):
                    raise AppError("draft_target_conflict")
                if parent["status"] == "published" and row["mode"] != "edit":
                    raise AppError("published_draft_immutable")
            retried = _retry(conn, owner, "draft", idempotency_key, fingerprint)
            if retried:
                draft_id = retried["draft_id"]
                already = True
            else:
                if product_id:
                    product = conn.execute(
                        "SELECT * FROM product_records WHERE owner=? AND product_id=?",
                        (owner, product_id),
                    ).fetchone()
                    if not product or stored_record_hash(product) != record_hash:
                        raise AppError("record_version_conflict")
                old = conn.execute(
                    "SELECT draft_id FROM draft_fingerprints WHERE owner=? AND fingerprint=?",
                    (owner, fingerprint),
                ).fetchone()
                if source_draft_id and parent["status"] != "published":
                    previous_link = conn.execute(
                        "SELECT product_id,record_hash FROM draft_products WHERE draft_id=?",
                        (source_draft_id,),
                    ).fetchone()
                    matching_link = (
                        (not product_id and not previous_link)
                        or previous_link
                        and previous_link["product_id"] == product_id
                        and previous_link["record_hash"] == record_hash
                    )
                    unchanged = (
                        matching_link
                        and all(
                            parent[key] == row[key]
                            for key in (
                                "content_hash",
                                "base_revision_id",
                                "policy_version",
                                "schema_version",
                                "template_name",
                            )
                        )
                        and json.loads(parent["refs_json"]) == (row.get("refs") or {})
                        and json.loads(parent["validation_json"]) == row["validation"]
                    )
                    if unchanged:
                        old = {"draft_id": source_draft_id}
                already = bool(old)
                draft_id = old["draft_id"] if old else new_id("drf")
                if not old:
                    record = {
                        "draft_id": draft_id,
                        "status": "validated" if row["validation"]["ok"] else "drafted",
                        "published_revision_id": None,
                        "created_at": now,
                        "updated_at": now,
                        **{
                            key: value
                            for key, value in row.items()
                            if key not in {"validation", "refs"}
                        },
                        "validation_json": json.dumps(row["validation"], ensure_ascii=False),
                        "refs_json": json.dumps(row.get("refs") or {}, ensure_ascii=False),
                    }
                    columns = ", ".join(record)
                    marks = ", ".join(f":{key}" for key in record)
                    conn.execute(f"INSERT INTO drafts ({columns}) VALUES ({marks})", record)
                    if source_draft_id:
                        conn.execute(
                            "INSERT INTO draft_versions VALUES (?,?)", (draft_id, source_draft_id)
                        )
                    conn.execute(
                        "INSERT INTO draft_fingerprints VALUES (?,?,?)",
                        (owner, fingerprint, draft_id),
                    )
                    if product_id:
                        conn.execute(
                            "INSERT INTO draft_products VALUES (?,?,?,?)",
                            (draft_id, owner, product_id, record_hash),
                        )
                _remember_request(
                    conn, owner, "draft", idempotency_key, fingerprint, {"draft_id": draft_id}
                )
    return {**cast(dict, get_draft(draft_id, owner)), "already": already}


def product_drafts(product_id, owner):
    with connect() as conn:
        rows = conn.execute(
            "SELECT p.draft_id,p.record_hash FROM draft_products p JOIN drafts d ON d.draft_id=p.draft_id WHERE p.product_id=? AND p.owner=? ORDER BY d.updated_at DESC",
            (product_id, owner),
        ).fetchall()
    return [
        {**cast(dict, get_draft(row["draft_id"], owner)), "record_hash": row["record_hash"]}
        for row in rows
    ]


def save_completion(draft_id, owner, result):
    with connect() as conn:
        with transaction(conn):
            link = conn.execute(
                "SELECT * FROM draft_products WHERE draft_id=? AND owner=?", (draft_id, owner)
            ).fetchone()
            current = conn.execute(
                "SELECT * FROM product_records WHERE product_id=? AND owner=?",
                (result["product_id"], owner),
            ).fetchone()
            if (
                not link
                or not current
                or stored_record_hash(current) != result["record_hash"]
                or link["record_hash"] != result["record_hash"]
            ):
                raise AppError("record_version_conflict")
            conn.execute(
                "INSERT INTO draft_completions VALUES (?,?,?,?) ON CONFLICT(draft_id) DO UPDATE SET result_json=excluded.result_json,updated_at=excluded.updated_at",
                (draft_id, owner, json.dumps(result, ensure_ascii=False), time.time()),
            )
            if result.get("outcome") == "draft_reported":
                conn.execute(
                    "UPDATE drafts SET status='preview_verified',updated_at=? WHERE draft_id=? AND status NOT IN ('published','publishing')",
                    (time.time(), draft_id),
                )


def get_completion(draft_id, owner):
    with connect() as conn:
        row = conn.execute(
            "SELECT result_json FROM draft_completions WHERE draft_id=? AND owner=?",
            (draft_id, owner),
        ).fetchone()
    return json.loads(row["result_json"]) if row else None
