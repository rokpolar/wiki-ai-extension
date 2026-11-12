"""Backfill manifests, checkpoints and target leases."""

from __future__ import annotations

import secrets
from contextvars import ContextVar

import app.images.acquisition as _image_acquisition
import app.images.jobs as _image_jobs
import app.images.judgment as _image_judgment
import app.images.photo_field as _image_photo_field
import app.images.sources as _image_sources
from app.core.config import settings
from app.core.errors import AppError
from app.core.hashing import canonical_json as _json
from app.core.hashing import digest as _digest
from app.core.jsonutil import loads as _loads
from app.core.timeutil import now as _now
from app.storage.db import transaction
from app.storage.pipeline import connect

_APPLY_LEASE_SEC = 300

_APPLY_LEASE = ContextVar("photo_apply_lease", default=None)


def canonical_manifest(manifest):
    body = {key: value for key, value in manifest.items() if key != "manifest_hash"}
    return {**body, "manifest_hash": _digest(body)}


def plan_revisions(start, end, *, read_revision, read_latest, now=None):
    """Read-only planning. Callers must not pass functions that write."""
    items = []
    for revision_id in range(start, end + 1):
        try:
            original = read_revision(revision_id)
        except (OSError, TimeoutError, ConnectionError, ValueError) as exc:
            items.append(
                {
                    "base_revision_id": revision_id,
                    "hold_reason": "source_unavailable",
                    "detail": type(exc).__name__,
                }
            )
            continue
        if not original or original.get("ambiguous"):
            items.append(
                {
                    "base_revision_id": revision_id,
                    "hold_reason": original.get("hold_reason") if original else "ambiguous_target",
                    "page_title": (original or {}).get("page_title"),
                    "page_id": (original or {}).get("page_id"),
                }
            )
            continue
        try:
            latest = read_latest(original["page_id"], original["page_title"])
        except (OSError, TimeoutError, ConnectionError, ValueError) as exc:
            items.append(
                {
                    "base_revision_id": revision_id,
                    "page_id": original.get("page_id"),
                    "page_title": original.get("page_title"),
                    "hold_reason": "source_unavailable",
                    "detail": type(exc).__name__,
                }
            )
            continue
        identity = _image_judgment.identity_from(
            latest.get("product") or {}, latest.get("page_title") or ""
        )
        observed = latest.get("observed") or {}
        match = (
            _image_judgment.judge_product_match(identity, observed)
            if observed
            else {
                "match_status": "needs_review",
                "evidence": "",
            }
        )
        rights = (
            _image_judgment.judge_rights(observed)
            if observed
            else {
                "rights_status": "needs_review",
                "evidence": "",
                "failure_reason": "search_not_performed",
            }
        )
        hold = ""
        if not latest.get("product_id") and not latest.get("page_id"):
            hold = "ambiguous_target"
        elif not observed:
            hold = "search_not_performed"
        elif match["match_status"] == "rejected":
            hold = "model_mismatch"
        elif match["match_status"] != "verified":
            hold = "product_match_needs_review"
        elif rights["rights_status"] != "verified":
            hold = rights.get("failure_reason") or "rights_unverified"
        items.append(
            {
                "account_id": latest.get("account_id"),
                "wiki_id": latest.get("wiki_id"),
                "page_id": latest.get("page_id"),
                "page_title": latest.get("page_title"),
                "product_id": latest.get("product_id"),
                "base_revision_id": revision_id,
                "latest_revision_id": latest.get("revision_id"),
                "body_hash": latest.get("body_hash"),
                "candidate_filename": (observed or {}).get("filename") or "",
                "candidate_url": (observed or {}).get("image_url") or "",
                "byte_hash": (observed or {}).get("sha256") or "",
                "match_status": match["match_status"],
                "rights_status": rights["rights_status"],
                "evidence": match.get("evidence") or rights.get("evidence") or "",
                "evidence_at": now or _now(),
                "planned_change": "set_photo"
                if not hold and not _image_photo_field.photo_value(latest.get("wikitext") or "")
                else "hold"
                if hold
                else "none",
                "hold_reason": hold,
                "existing_photo": latest.get("photo") or "",
                "official_source_url": latest.get("official_source_url") or "",
                "stored_candidates": latest.get("stored_candidates") or [],
            }
        )
    return canonical_manifest({"items": items})


def _recheck_source(item, identity):
    """Fetch the source again. Manifest verdicts are not reused."""
    url = item.get("official_source_url") or item.get("candidate_url") or ""
    if not url:
        return {}
    try:
        fetched = _image_acquisition.default_html_fetcher(url)
    except (OSError, TimeoutError, ConnectionError, ValueError):
        return {"fetch_error": True, "transient": True}
    if fetched.get("status") not in (None, 200):
        return {"fetch_error": True}
    observations = _image_sources.source_candidates(
        fetched.get("text") or "", fetched.get("url") or url, identity
    )
    checked = []
    for observed in _image_judgment._prioritize_extracted(observations, identity)[
        : settings.PHOTO_MAX_CANDIDATES
    ]:
        _image_judgment._validate_observation(observed, _image_acquisition._image_bytes)
        checked.append(observed)
        if (
            observed.get("observed_file_status") == "ready"
            and _image_judgment.judge_product_match(identity, observed)["match_status"]
            == "verified"
            and _image_judgment.judge_rights(observed)["rights_status"] == "verified"
        ):
            return observed
    return checked[0] if checked else {}


def _report_key(item):
    try:
        return _image_jobs.target_key(
            page_id=item.get("page_id"), title=item.get("page_title") or ""
        )
    except ValueError:
        return (
            "unidentified:"
            + _digest(
                [item.get("base_revision_id"), item.get("product_id"), item.get("page_title")]
            )[:16]
        )


def _item_evidence(item, stored=None):
    rows = item.get("stored_candidates") or [] if stored is None else stored
    return _digest(
        {
            "product_id": item.get("product_id") or "",
            "official_source_url": item.get("official_source_url") or "",
            "candidate_url": item.get("candidate_url") or "",
            "revision_id": item.get("latest_revision_id") or item.get("base_revision_id") or "",
            "stored": sorted(
                (
                    row.get("candidate_id"),
                    row.get("sha256"),
                    row.get("rights_status"),
                    row.get("match_status"),
                    row.get("license_url") or "",
                )
                for row in rows
                if isinstance(row, dict)
            ),
        }
    )


def _checkpoint(conn, manifest_hash, key):
    return conn.execute(
        "SELECT * FROM photo_apply_checkpoints WHERE manifest_hash=? AND target_key=?",
        (manifest_hash, key),
    ).fetchone()


_TRANSITIONS = {
    "": {"held", "retryable", "running", "complete", "failed"},
    "held": {"held", "retryable", "running", "complete", "failed"},
    "retryable": {"retryable", "held", "running", "complete", "failed"},
    "running": {"running", "held", "retryable", "complete", "failed"},
    "failed": {"failed", "retryable", "held", "running"},
    "complete": {"complete"},
}


def _save_checkpoint(conn, manifest_hash, key, state, payload):
    prior = _checkpoint(conn, manifest_hash, key)
    current = prior["state"] if prior else ""
    if state not in _TRANSITIONS.get(current, set()):
        raise AppError("invalid_photo_transition")
    if state == "complete" and not payload.get("filename"):
        raise AppError("invalid_photo_transition")
    if (
        state in {"running", "complete"}
        and payload.get("reflected")
        and not payload.get("filename")
    ):
        raise AppError("invalid_photo_transition")
    conn.execute(
        "INSERT OR REPLACE INTO photo_apply_checkpoints VALUES (?,?,?,?,?)",
        (manifest_hash, key, state, _json(payload), _now()),
    )


def _claim_apply(item, manifest_hash, key, expected_prior):
    # The lease is scoped to the document, not the manifest: two batches cannot edit it.
    scope = _digest([item.get("account_id") or "", item.get("wiki_id") or "", key])
    token = secrets.token_hex(24)
    with connect() as conn:
        with transaction(conn):
            _image_jobs.ensure(conn)
            prior = _checkpoint(conn, manifest_hash, key)
            if (dict(prior) if prior else None) != (
                dict(expected_prior) if expected_prior else None
            ):
                return None
            saved = _loads(prior["result_json"], {}) if prior else {}
            if prior and prior["state"] == "running" and (saved.get("lock_until") or 0) > _now():
                return None
            claimed = conn.execute(
                "INSERT INTO photo_apply_leases VALUES (?,?,?) ON CONFLICT(scope) DO UPDATE SET "
                "token=excluded.token,expires_at=excluded.expires_at WHERE expires_at<=?",
                (scope, token, _now() + _APPLY_LEASE_SEC, _now()),
            ).rowcount
    return (scope, token) if claimed else None


def _renew_apply(conn, scope, token):
    changed = conn.execute(
        "UPDATE photo_apply_leases SET expires_at=? WHERE scope=? AND token=? AND expires_at>?",
        (_now() + _APPLY_LEASE_SEC, scope, token, _now()),
    ).rowcount
    if not changed:
        raise AppError("photo_apply_lease_lost")


def _assert_apply_lease():
    lease = _APPLY_LEASE.get()
    if lease:
        with connect() as conn:
            _renew_apply(conn, *lease)
