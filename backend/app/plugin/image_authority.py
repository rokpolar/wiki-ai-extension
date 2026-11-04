"""Image-scoped immutable administrator reviews. Private documents stay out of responses."""

from __future__ import annotations

import json
import time
import uuid

from app.storage.pipeline import connect, read_connection

REVIEWED_EVIDENCE = "Administrator reviewed evidence: "
USE_BLOCK_CODES = {
    "rejected": "model_mismatch",
    "needs_review": "product_match_unverified",
    "unavailable": "product_recheck_unavailable",
}
KINDS = {"manufacturer_media_kit", "explicit_permission", "user_owned", "published_license"}
PUBLIC_FIELDS = {
    "rights_holder",
    "grantor",
    "permission_date",
    "image_sha256",
    "purpose",
    "redistribution",
    "modification",
    "attribution",
    "expires_at",
    "withdrawal_terms",
}


class ImageUseBlocked(PermissionError):
    """A use-time gate failed. `code` names which one; approval history stays untouched."""

    def __init__(self, code, detail=None):
        super().__init__(code)
        self.code, self.detail = code, detail


def ensure(conn):
    conn.executescript("""
CREATE TABLE IF NOT EXISTS image_rights_documents (
 evidence_id TEXT PRIMARY KEY, owner TEXT NOT NULL, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL,
 candidate_id TEXT NOT NULL, sha256 TEXT NOT NULL, kind TEXT NOT NULL, metadata_json TEXT NOT NULL,
 private_document_id TEXT NOT NULL, reviewer TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS image_authority_events (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL,
 owner TEXT NOT NULL, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL, candidate_id TEXT NOT NULL,
 sha256 TEXT NOT NULL, decision TEXT NOT NULL, evidence_id TEXT NOT NULL, reviewer TEXT NOT NULL,
 reason TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TRIGGER IF NOT EXISTS image_authority_no_update BEFORE UPDATE ON image_authority_events
 BEGIN SELECT RAISE(ABORT, 'immutable_image_authority'); END;
CREATE TRIGGER IF NOT EXISTS image_authority_no_delete BEFORE DELETE ON image_authority_events
 BEGIN SELECT RAISE(ABORT, 'immutable_image_authority'); END;
CREATE TRIGGER IF NOT EXISTS image_rights_no_update BEFORE UPDATE ON image_rights_documents
 BEGIN SELECT RAISE(ABORT, 'immutable_image_evidence'); END;
CREATE TRIGGER IF NOT EXISTS image_rights_no_delete BEFORE DELETE ON image_rights_documents
 BEGIN SELECT RAISE(ABORT, 'immutable_image_evidence'); END;
""")


def scoped_candidate(principal, candidate_id, job_id=""):
    from app.plugin import store
    from app.plugin.photo_acquisition import public_job, require_image_job

    candidate = store.get_image_candidate(candidate_id, principal.username)
    if candidate:
        if (candidate.get("account_id"), candidate.get("wiki_id")) != (
            principal.account_id,
            principal.wiki_id,
        ):
            raise PermissionError("image_migration_or_scope_review")
        return candidate
    require_image_job(job_id, principal.username, principal.account_id, principal.wiki_id)
    candidate = next(
        (
            row
            for row in public_job(job_id)["candidates"]
            if row.get("candidate_id") == candidate_id
        ),
        None,
    )
    if candidate is None:
        raise ValueError("image_candidate_not_found")
    return candidate


def _binding(candidate, kind):
    keys = ["product_id", "source_page_url", "image_url"]
    if kind == "published_license":
        keys += [
            "rights_holder",
            "license_url",
            "license_name",
            "attribution_text",
            "reuse_basis_type",
            "rights_evidence",
        ]
    return {key: candidate.get(key) or "" for key in keys}


def _evaluate(event, document, stored, candidate):
    """Apply the approval rules to loaded rows. Bulk and single reads share this decision."""
    if not event or event["decision"] != "approved" or event["sha256"] != candidate.get("sha256"):
        return None
    if not document:
        return None
    metadata = json.loads(document["metadata_json"])
    if stored and (
        stored["match_status"] != "verified"
        or stored["rights_status"] != "verified"
        or stored["sha256"] != candidate.get("sha256")
        or _binding(dict(stored), document["kind"]) != metadata.get("_binding")
    ):
        return None
    if metadata.get("_binding") != _binding(candidate, document["kind"]):
        return None
    if metadata.get("expires_at") and metadata["expires_at"] <= time.time():
        return None
    return {
        "event_id": event["event_id"],
        "evidence_id": event["evidence_id"],
        "kind": document["kind"],
        "reviewer": event["reviewer"],
        "metadata": metadata,
    }


def review_lookup(conn, principal, stored):
    """Load scoped reviews once and answer like current_review for each candidate."""
    scope = (principal.username, principal.account_id, principal.wiki_id)
    latest, by_sha = {}, {}
    for row in conn.execute(
        "SELECT * FROM image_authority_events WHERE owner=? AND account_id=? AND wiki_id=? ORDER BY sequence",
        scope,
    ):
        latest[row["candidate_id"]] = row
        by_sha.setdefault(row["sha256"], set()).add(row["candidate_id"])
    documents = {
        row["evidence_id"]: row
        for row in conn.execute(
            "SELECT * FROM image_rights_documents WHERE owner=? AND account_id=? AND wiki_id=?",
            scope,
        )
    }

    def review(candidate):
        candidate_id = candidate.get("candidate_id")
        if not candidate_id and candidate.get("sha256"):
            return next(
                filter(
                    None,
                    (
                        review({**candidate, "candidate_id": found})
                        for found in by_sha.get(candidate["sha256"], ())
                    ),
                ),
                None,
            )
        event = latest.get(candidate_id or "")
        return _evaluate(
            event,
            documents.get(event["evidence_id"]) if event else None,
            stored.get(candidate_id),
            candidate,
        )

    return review


def current_review(principal, candidate):
    if not candidate.get("candidate_id") and candidate.get("sha256"):
        with read_connection() as conn:
            if (
                conn is None
                or not conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='image_authority_events'"
                ).fetchone()
            ):
                return None
            ids = [
                row[0]
                for row in conn.execute(
                    "SELECT DISTINCT candidate_id FROM image_authority_events WHERE owner=? AND account_id=? AND wiki_id=? AND sha256=?",
                    (
                        principal.username,
                        principal.account_id,
                        principal.wiki_id,
                        candidate["sha256"],
                    ),
                )
            ]
        for candidate_id in ids:
            review = current_review(principal, {**candidate, "candidate_id": candidate_id})
            if review:
                return review
        return None
    with read_connection() as conn:
        if (
            conn is None
            or not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='image_authority_events'"
            ).fetchone()
        ):
            return None
        row = conn.execute(
            """SELECT * FROM image_authority_events WHERE owner=? AND account_id=?
            AND wiki_id=? AND candidate_id=? ORDER BY sequence DESC LIMIT 1""",
            (
                principal.username,
                principal.account_id,
                principal.wiki_id,
                candidate.get("candidate_id") or "",
            ),
        ).fetchone()
        if not row:
            return None
        document = conn.execute(
            "SELECT * FROM image_rights_documents WHERE evidence_id=?", (row["evidence_id"],)
        ).fetchone()
        stored = conn.execute(
            "SELECT * FROM image_candidates WHERE candidate_id=? AND owner=? AND account_id=? AND wiki_id=?",
            (
                candidate.get("candidate_id"),
                principal.username,
                principal.account_id,
                principal.wiki_id,
            ),
        ).fetchone()
        return _evaluate(row, document, stored, candidate)


def require_approved(principal, candidate):
    review = current_review(principal, candidate)
    if not review:
        raise PermissionError("image_admin_approval_required")
    return review


def validate_use(principal, candidate):
    from app.plugin.image_rights import assess_rights
    from app.plugin.photo_acquisition import recheck_product

    review = require_approved(principal, candidate)
    if review["kind"] == "published_license":
        current = assess_rights(candidate)
        if current["rights_status"] != "verified" or current.get(
            "rights_evidence"
        ) != candidate.get("rights_evidence"):
            raise ImageUseBlocked("image_rights_changed")
    # Grants say an image may be used, never that it still shows this product.
    recheck = recheck_product(principal, candidate)
    if recheck["match_status"] != "verified":
        raise ImageUseBlocked(USE_BLOCK_CODES[recheck["match_status"]], recheck)
    return review


def record_review(session, principal, candidate_id, *, decision, reason, evidence=None, job_id=""):
    if not session.is_admin or session.username != principal.username:
        raise PermissionError("image_admin_required")
    if decision not in {"approved", "held", "rejected", "revoked"} or not reason.strip():
        raise ValueError("image_review_decision_required")
    candidate = scoped_candidate(principal, candidate_id, job_id)
    data = dict(evidence or {})
    kind = data.pop("kind", "published_license")
    private_id = str(data.pop("document_id", ""))
    if kind not in KINDS or set(data) - PUBLIC_FIELDS:
        raise ValueError("image_evidence_fields_invalid")
    sha = candidate.get("sha256") or ""
    evidence_id = ""
    if decision == "approved":
        if not sha or candidate.get("match_status") != "verified":
            raise ValueError("image_model_unverified")
        if kind == "published_license":
            if candidate.get("rights_status") != "verified":
                raise ValueError("image_rights_unverified")
        else:
            required = (
                "rights_holder",
                "grantor",
                "permission_date",
                "purpose",
                "attribution",
                "withdrawal_terms",
            )
            if not private_id or any(not str(data.get(key) or "").strip() for key in required):
                raise ValueError("image_written_evidence_incomplete")
            if (
                data.get("image_sha256") != sha
                or data.get("redistribution") is not True
                or data.get("modification") is not True
            ):
                raise ValueError("image_permission_scope_incompatible")
            if "sffwiki" not in data["purpose"].casefold():
                raise ValueError("image_permission_purpose_incompatible")
        if data.get("expires_at") and (
            type(data["expires_at"]) not in (int, float) or data["expires_at"] <= time.time()
        ):
            raise ValueError("image_permission_expired")
        data["_binding"] = _binding(candidate, kind)
        evidence_id = "imgrights_" + uuid.uuid4().hex
    now = time.time()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if evidence_id:
            conn.execute(
                "INSERT INTO image_rights_documents VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    evidence_id,
                    principal.username,
                    principal.account_id,
                    principal.wiki_id,
                    candidate_id,
                    sha,
                    kind,
                    json.dumps(data, ensure_ascii=False),
                    private_id,
                    session.username,
                    now,
                ),
            )
        event_id = "imgreview_" + uuid.uuid4().hex
        conn.execute(
            """INSERT INTO image_authority_events
            (event_id,owner,account_id,wiki_id,candidate_id,sha256,decision,evidence_id,reviewer,reason,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                event_id,
                principal.username,
                principal.account_id,
                principal.wiki_id,
                candidate_id,
                sha,
                decision,
                evidence_id,
                session.username,
                reason,
                now,
            ),
        )
        if decision == "approved" and kind != "published_license":
            conn.execute(
                "UPDATE image_candidates SET rights_status='verified', rights_evidence=?, reuse_basis_type=?, reuse_basis=?, license_name='Written permission', license_url='', attribution_text=?, rights_holder=?, status=? WHERE candidate_id=? AND owner=? AND account_id=? AND wiki_id=?",
                (
                    REVIEWED_EVIDENCE + evidence_id,
                    kind,
                    "Administrator-reviewed permission " + evidence_id,
                    data["attribution"],
                    data["rights_holder"],
                    "validated"
                    if json.loads(candidate.get("file_validation_json") or "{}").get("result")
                    == "valid_image"
                    else candidate.get("status") or "rights_review_required",
                    candidate_id,
                    principal.username,
                    principal.account_id,
                    principal.wiki_id,
                ),
            )
        if decision != "approved":
            # Only an administrator grant ends here; a public licence is checked on its own.
            conn.execute(
                """UPDATE image_candidates SET rights_status='needs_review',
                status=CASE WHEN COALESCE(wiki_filename,'')='' THEN 'rights_review_required' ELSE status END
                WHERE candidate_id=? AND owner=? AND account_id=? AND wiki_id=? AND rights_evidence LIKE ?""",
                (
                    candidate_id,
                    principal.username,
                    principal.account_id,
                    principal.wiki_id,
                    REVIEWED_EVIDENCE + "%",
                ),
            )
    return {
        "event_id": event_id,
        "candidate_id": candidate_id,
        "decision": decision,
        "evidence_id": evidence_id,
        "reviewer": session.username,
        "reviewed_at": now,
    }


def audit_reviews(principal, candidate_id):
    with connect() as conn:
        rows = conn.execute(
            """SELECT event_id,decision,evidence_id,reviewer,reason,created_at FROM image_authority_events
            WHERE owner=? AND account_id=? AND wiki_id=? AND candidate_id=? ORDER BY sequence""",
            (principal.username, principal.account_id, principal.wiki_id, candidate_id),
        ).fetchall()
    return [dict(row) for row in rows]
