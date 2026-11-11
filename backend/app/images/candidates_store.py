"""Image candidate and orphan upload persistence."""

import json
import time

from app.storage.db import connect, transaction
from app.storage.requests import new_id


def save_image_candidate(record: dict, *, deduplicate: bool = False) -> dict:
    now = time.time()
    row = {
        "candidate_id": record.get("candidate_id") or new_id("img"),
        "created_at": now,
        "updated_at": now,
        "error_code": None,
        "mime": None,
        "width": None,
        "height": None,
        "sha256": None,
        "wiki_filename": None,
        "uploaded_at": None,
        "provenance_status": None,
        **record,
    }
    columns = ", ".join(row)
    marks = ", ".join(f":{key}" for key in row)
    with connect() as conn, transaction(conn, enabled=bool(deduplicate and row.get("sha256"))):
        if deduplicate and row.get("sha256"):
            previous = conn.execute(
                "SELECT * FROM image_candidates WHERE owner=? AND account_id=? AND wiki_id=? AND product_id=? AND source_page_url=? AND image_url=? AND sha256=? ORDER BY created_at DESC",
                tuple(
                    row.get(key) or ""
                    for key in (
                        "owner",
                        "account_id",
                        "wiki_id",
                        "product_id",
                        "source_page_url",
                        "image_url",
                        "sha256",
                    )
                ),
            ).fetchall()
            keys = (
                "rights_evidence",
                "rights_holder",
                "license_name",
                "license_url",
                "reuse_basis_type",
                "attribution_text",
                "match_status",
                "acquisition_job_id",
            )
            existing = next(
                (
                    dict(item)
                    for item in previous
                    if all((item[key] or "") == (row.get(key) or "") for key in keys)
                ),
                None,
            )
            if existing:
                fields = {
                    key: row.get(key)
                    for key in (
                        "file_validation_json",
                        "mime",
                        "width",
                        "height",
                        "error_code",
                        "status",
                    )
                    if key in row
                }
                fields["updated_at"] = now
                if existing.get("wiki_filename") and row.get("status") == "validated":
                    fields["status"] = existing["status"]
                conn.execute(
                    "UPDATE image_candidates SET "
                    + ", ".join(key + "=?" for key in fields)
                    + " WHERE candidate_id=?",
                    (*fields.values(), existing["candidate_id"]),
                )
                return {**existing, **fields}
        conn.execute(f"INSERT INTO image_candidates ({columns}) VALUES ({marks})", row)
    return row


def get_image_candidate(candidate_id: str, owner: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM image_candidates WHERE candidate_id = ? AND owner = ?",
            (candidate_id, owner),
        ).fetchone()
    return dict(found) if found else None


def write_image_candidate(conn, candidate_id: str, **fields) -> None:
    """Update inside the caller's transaction, so it commits with the caller's other rows."""
    fields["updated_at"] = time.time()
    assignments = ", ".join(f"{key} = :{key}" for key in fields)
    conn.execute(
        f"UPDATE image_candidates SET {assignments} WHERE candidate_id = :candidate_id",
        {**fields, "candidate_id": candidate_id},
    )


def update_image_candidate(candidate_id: str, **fields) -> None:
    with connect() as conn:
        write_image_candidate(conn, candidate_id, **fields)


def record_orphan_upload(owner: str, page_title: str, filenames: list[str], reason: str) -> str:
    record_id = new_id("orph")
    with connect() as conn:
        conn.execute(
            "INSERT INTO orphan_uploads VALUES (?, ?, ?, ?, ?, ?)",
            (record_id, owner, page_title, json.dumps(filenames), reason[:500], time.time()),
        )
    return record_id
