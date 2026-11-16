"""Image candidate and orphan upload persistence."""

import json
import time

from app.core.errors import AppError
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


def save_discovered_candidate(conn, job, candidate):
    """Persist a server-observed external candidate in the shared upload store.

    Run in the acquisition transaction. Stable IDs retain reviews and upload receipts;
    changed bytes invalidate upload eligibility without replacing an uncertain receipt.
    """
    cid = candidate["candidate_id"]
    previous = conn.execute(
        "SELECT * FROM image_candidates WHERE candidate_id=?", (cid,)
    ).fetchone()
    receipts_exist = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='image_upload_receipts'"
    ).fetchone()
    if (
        receipts_exist
        and conn.execute(
            "SELECT 1 FROM image_upload_receipts WHERE candidate_id=? AND lease_until>?",
            (cid, time.time()),
        ).fetchone()
    ):
        raise AppError("image_upload_already_running")
    validation = candidate.get("file_validation") or {}
    valid = candidate.get("file_status") == "ready"
    status = (
        "validated"
        if valid and candidate["rights_status"] == "verified"
        else "rights_review_required"
        if valid
        else "failed"
    )
    row = {
        **{
            key: candidate.get(key) or ""
            for key in (
                "product_id",
                "source_page_url",
                "image_url",
                "rights_holder",
                "reuse_basis",
                "reuse_basis_type",
                "license_name",
                "license_url",
                "attribution_text",
                "rights_status",
                "rights_evidence",
                "match_status",
                "sha256",
            )
        },
        "owner": job["owner"],
        "account_id": job["account_id"],
        "wiki_id": job["wiki_id"],
        "acquisition_job_id": job["job_id"],
        "match_evidence": candidate["evidence"],
        "server_match_evidence": candidate["evidence"],
        "changes": "none",
        "review_status": "pending_review",
        "status": status,
        "error_code": None
        if status == "validated"
        else ("rights_review_required" if valid else "invalid_image"),
        "mime": validation.get("mime"),
        "width": validation.get("width"),
        "height": validation.get("height"),
        "file_validation_json": json.dumps(validation),
    }
    now = time.time()
    if previous:
        if previous["sha256"] and previous["sha256"] != row["sha256"]:
            # Keep the original byte binding so rights supplementation cannot accept
            # changed bytes or abandon a receipt from an uncertain earlier upload.
            row.update(status="failed", error_code="invalid_image", sha256=previous["sha256"])
        elif previous["wiki_filename"] or previous["error_code"] == "upload_outcome_unknown":
            row.update(status=previous["status"], error_code=previous["error_code"])
        write_image_candidate(conn, cid, **row)
    else:
        row.update(candidate_id=cid, created_at=now, updated_at=now)
        columns = ",".join(row)
        conn.execute(
            f"INSERT INTO image_candidates ({columns}) VALUES ({','.join('?' for _ in row)})",
            tuple(row.values()),
        )
