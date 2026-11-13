"""Leased backfill application, recheck and recovery."""

from __future__ import annotations

from threading import Event, Thread

import app.images.acquisition as _image_acquisition
import app.images.backfill_manifest as _image_backfill_manifest
import app.images.extract as _image_extract
import app.images.jobs as _image_jobs
import app.images.judgment as _image_judgment
import app.images.photo_field as _image_photo_field
import app.images.sources as _image_sources
import app.images.upload as _image_upload
from app.core.config import settings
from app.core.errors import AppError
from app.core.hashing import canonical_json as _json
from app.core.jsonutil import loads as _loads
from app.core.timeutil import now as _now
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.uploads import (
    PROVENANCE_ERRORS,
)
from app.storage.db import transaction
from app.storage.pipeline import connect, read_connection


def _pulse_apply(lease, stopped):
    while not stopped.wait(min(30, _image_backfill_manifest._APPLY_LEASE_SEC / 3)):
        try:
            with connect() as conn:
                _image_backfill_manifest._renew_apply(conn, *lease)
        except Exception:
            # Every subsequent write checks the token again and fails closed.
            return


def scope_candidate_rows(rows, account_id, wiki_id):
    """Mark which candidate rows prove this wiki. Others stay visible for migration review."""
    scoped = []
    for row in rows:
        data = dict(row)
        owned = bool(
            data.get("account_id")
            and data.get("wiki_id")
            and data.get("account_id") == account_id
            and data.get("wiki_id") == wiki_id
        )
        data["wiki_scoped"] = owned
        data["migration_review"] = not owned
        scoped.append(data)
    return scoped


def _owned_candidates(owner, product_id, account_id, wiki_id):
    if not owner or not product_id or not account_id or not wiki_id:
        return []
    with connect() as conn:
        _image_jobs.ensure(conn)
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "image_candidates" not in tables:
            return []
        rows = conn.execute(
            "SELECT * FROM image_candidates WHERE owner=? AND product_id=?",
            (owner, product_id),
        ).fetchall()
    return scope_candidate_rows(rows, account_id, wiki_id)


def _validated_candidate(item, observed, match, rights):
    return {
        "candidate_id": observed.get("candidate_id") or "",
        "product_id": item.get("product_id") or "",
        "account_id": item.get("account_id") or "",
        "wiki_id": item.get("wiki_id") or "",
        "page_title": item.get("page_title") or observed.get("page_title") or "",
        "image_url": observed.get("image_url") or "",
        "source_page_url": observed.get("source_page_url") or "",
        "sha256": observed.get("sha256") or "",
        "mime": observed.get("mime") or "",
        "width": observed.get("width"),
        "height": observed.get("height"),
        "match_status": match.get("match_status"),
        "rights_status": rights.get("rights_status"),
        "evidence": match.get("evidence") or "",
        "rights_evidence": rights.get("evidence") or rights.get("rights_evidence") or "",
        "rights_holder": observed.get("rights_holder") or "",
        "reuse_basis": observed.get("reuse_basis") or observed.get("license_name") or "",
        "reuse_basis_type": observed.get("reuse_basis_type") or "",
        "license_name": observed.get("license_name") or "",
        "license_url": observed.get("license_url") or "",
        "attribution_text": observed.get("attribution_text") or "",
        "verified_at": _now(),
    }


def _remember(manifest_hash, key, state, payload):
    with connect() as conn:
        with transaction(conn):
            _image_jobs.ensure(conn)
            lease = _image_backfill_manifest._APPLY_LEASE.get()
            if lease:
                _image_backfill_manifest._renew_apply(conn, *lease)
                prior = _image_backfill_manifest._checkpoint(conn, manifest_hash, key)
                payload = {**(_loads(prior["result_json"], {}) if prior else {}), **payload}
            _image_backfill_manifest._save_checkpoint(conn, manifest_hash, key, state, payload)


def _finish(manifest_hash, key, state, payload, **public):
    _remember(
        manifest_hash,
        key,
        state,
        {**payload, "hold_reason": public.get("hold_reason", ""), "stage": state},
    )
    return {"target_key": key, "applied": False, **public}


def _recover_completed(latest, item, prior, observed, file_lookup, renderer):
    if (
        latest.get("product_id")
        and item.get("product_id")
        and latest["product_id"] != item["product_id"]
    ):
        return None
    current = _image_photo_field.photo_value(latest.get("wikitext") or "")
    if not current:
        return None
    intended, sha = "", ""
    if prior and prior.get("filename") and prior.get("sha256"):
        intended, sha = prior["filename"], prior["sha256"]
    elif (
        observed.get("filename")
        and observed.get("sha256")
        and _image_upload._same_filename(observed.get("filename"), current)
    ):
        intended, sha = observed["filename"], observed["sha256"]
    if not intended or not _image_upload._same_filename(current, intended):
        return None
    proven = _image_upload._proven_file(file_lookup, current, sha)
    if not proven or proven.get("transient"):
        return proven
    rendered = renderer(latest.get("wikitext") or "") or ""
    if proven["filename"].replace("_", " ") not in rendered.replace("_", " "):
        return None
    return proven


def _receipt(item, latest, **extra):
    return {
        "account_id": item.get("account_id") or "",
        "wiki_id": item.get("wiki_id") or "",
        "product_id": item.get("product_id") or "",
        "base_revision_id": item.get("latest_revision_id"),
        "last_revision_id": (latest or {}).get("revision_id"),
        "write_intent": extra.get("write_intent") or "",
        **extra,
    }


def _conflict(exc):
    return isinstance(exc, WikiApiError) and exc.code in {"editconflict", "pagedeleted"}


def _prior_payload(manifest_hash, key):
    with connect() as conn:
        _image_jobs.ensure(conn)
        row = _image_backfill_manifest._checkpoint(conn, manifest_hash, key)
    if not row:
        return None
    payload = _loads(row["result_json"], {})
    payload["state"] = row["state"]
    return payload


def _blocked_use(manifest_hash, key, evidence, exc):
    """Hold a write a use-time gate refused. Only a source outage may clear by itself."""
    code = getattr(exc, "code", "image_admin_approval_required")
    details = {"evidence": evidence}
    if getattr(exc, "detail", None):
        details["product_recheck"] = exc.detail
    if code == "product_recheck_unavailable":
        details["next_retry_at"] = _now() + settings.PHOTO_BACKFILL_RETRY_SEC
        return _finish(manifest_hash, key, "retryable", details, hold_reason=code)
    return _finish(manifest_hash, key, "held", details, hold_reason=code)


def _record_verified_reflection(item, latest, filename, sha, revision):
    scope = [latest.get(key) or item.get(key) or "" for key in ("owner", "account_id", "wiki_id")]
    if not all(scope) or not revision:
        return
    key = _image_jobs.target_key(
        page_id=latest.get("page_id"), title=latest.get("page_title") or ""
    )
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM image_jobs WHERE owner=? AND account_id=? AND wiki_id=? AND target_key=? AND product_id=?",
            (*scope, key, item.get("product_id") or ""),
        ).fetchone()
        if not row:
            return
        conn.execute(
            "UPDATE image_jobs SET wiki_filename=?,file_status='verified',reflect_status='verified',result_revision_id=?,failure_reason='',next_retry_at=NULL,updated_at=? WHERE job_id=?",
            (filename, revision, _now(), row["job_id"]),
        )
        _image_jobs.append_event(
            conn,
            source_ref=f"manifest-reflected:{row['job_id']}:{revision}",
            kind="manifest_reflected",
            owner=scope[0],
            account_id=scope[1],
            wiki_id=scope[2],
            job_id=row["job_id"],
            product_id=row["product_id"],
            result_revision_id=revision,
            payload={"filename": filename, "sha256": sha},
        )


class _Stop(Exception):
    """Ends one manifest item early with the result _apply_one returns."""

    def __init__(self, result):
        super().__init__(result.get("hold_reason", ""))
        self.result = result


def _check_target(item, latest, prior, *, manifest_hash, key, evidence, file_lookup, renderer):
    """Hold a changed page; settle a write another run already completed."""
    if latest.get("page_id") and item.get("page_id") and latest["page_id"] != item["page_id"]:
        raise _Stop(
            _finish(manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate")
        )
    if (
        latest.get("product_id")
        and item.get("product_id")
        and latest["product_id"] != item["product_id"]
    ):
        raise _Stop(
            _finish(manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate")
        )
    revision_matches = latest.get("revision_id") == item.get("latest_revision_id") and latest.get(
        "body_hash"
    ) == item.get("body_hash")
    if not revision_matches:
        recovered = _recover_completed(
            latest, item, prior, latest.get("observed") or {}, file_lookup, renderer
        )
        if recovered and recovered.get("transient"):
            raise _Stop(
                _finish(
                    manifest_hash,
                    key,
                    "retryable",
                    {
                        "evidence": evidence,
                        "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                    },
                    hold_reason="source_unavailable",
                )
            )
        if recovered and recovered.get("filename"):
            _remember(
                manifest_hash,
                key,
                "complete",
                _receipt(
                    item,
                    latest,
                    evidence=evidence,
                    filename=recovered["filename"],
                    sha256=recovered["sha256"],
                    stage="complete",
                    kept=True,
                ),
            )
            raise _Stop(
                {
                    "target_key": key,
                    "applied": False,
                    "already": True,
                    "revision_id": latest.get("revision_id"),
                    "filename": recovered["filename"],
                    "hold_reason": "",
                }
            )
        raise _Stop(
            _finish(manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate")
        )


def _keep_existing_photo(item, latest, *, manifest_hash, key, evidence, file_lookup):
    """Never replace a verified photo. Returns the current photo value, if any."""
    current = _image_photo_field.photo_value(latest.get("wikitext") or "")
    if current:
        looked = file_lookup(current)
        if looked.get("transient"):
            raise _Stop(
                _finish(
                    manifest_hash,
                    key,
                    "retryable",
                    {
                        "evidence": evidence,
                        "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                    },
                    hold_reason="source_unavailable",
                )
            )
        if looked.get("observed_file_status") == "verified":
            _remember(
                manifest_hash,
                key,
                "complete",
                _receipt(
                    item,
                    latest,
                    evidence=evidence,
                    filename=looked.get("filename") or current,
                    sha256=looked.get("sha256") or "",
                    stage="complete",
                    kept=True,
                ),
            )
            raise _Stop(
                {
                    "target_key": key,
                    "applied": False,
                    "already": True,
                    "revision_id": latest.get("revision_id"),
                    "filename": looked.get("filename") or current,
                    "hold_reason": "",
                }
            )
        raise _Stop(
            _finish(
                manifest_hash,
                key,
                "held",
                {"evidence": evidence},
                hold_reason="existing_photo_preserved",
            )
        )
    return current


def _choose_candidate(item, latest, stored, *, manifest_hash, key, evidence, uploader):
    """The verified, rights-checked candidate to upload, and the uploader's gate."""
    identity = _image_judgment.identity_from(
        latest.get("product") or {}, latest.get("page_title") or ""
    )
    observed = dict(latest.get("observed") or {})
    if not observed.get("image_url") and (
        item.get("official_source_url") or item.get("candidate_url")
    ):
        observed = _image_backfill_manifest._recheck_source(item, identity) or observed
    scoped = [row for row in stored if row.get("wiki_scoped") and row.get("source_page_url")]
    if not observed.get("sha256") and scoped:
        refreshed = _image_backfill_manifest._recheck_source(
            {
                "official_source_url": scoped[0].get("source_page_url") or "",
                "candidate_url": scoped[0].get("image_url") or "",
            },
            identity,
        )
        if refreshed.get("fetch_error"):
            raise _Stop(
                _finish(
                    manifest_hash,
                    key,
                    "retryable",
                    {
                        "evidence": evidence,
                        "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                    },
                    hold_reason="source_unavailable",
                )
            )
        if refreshed.get("sha256") and refreshed["sha256"] == scoped[0].get("sha256"):
            observed = refreshed
        elif refreshed.get("sha256"):
            raise _Stop(
                _finish(
                    manifest_hash,
                    key,
                    "held",
                    {"evidence": evidence, "candidate_ids": [scoped[0].get("candidate_id")]},
                    hold_reason="rights_unverified",
                )
            )
    if stored and not observed.get("sha256"):
        raise _Stop(
            _finish(
                manifest_hash,
                key,
                "held",
                {
                    "evidence": evidence,
                    "candidate_ids": [row.get("candidate_id") for row in stored],
                },
                hold_reason="rights_unverified",
            )
        )
    if observed.get("observed_file_status") in {"invalid", "quality_review"}:
        raise _Stop(
            _finish(
                manifest_hash,
                key,
                "held",
                {"evidence": evidence, "file_validation": observed.get("file_validation") or {}},
                hold_reason="candidate_invalid"
                if observed["observed_file_status"] == "invalid"
                else "quality_review_required",
            )
        )
    match = _image_judgment.judge_product_match(identity, observed)
    rights = _image_judgment.judge_rights(observed)
    if match["match_status"] != "verified" or rights["rights_status"] != "verified":
        reason = match.get("failure_reason") or rights.get("failure_reason") or "rights_unverified"
        state = "retryable" if reason == "source_unavailable" else "held"
        raise _Stop(
            _finish(
                manifest_hash,
                key,
                state,
                {
                    "evidence": evidence,
                    "next_retry_at": _image_acquisition._schedule(reason, 1, _now()),
                },
                hold_reason=reason,
            )
        )
    candidate = _validated_candidate(item, observed, match, rights)
    approved_record = next(
        (
            record
            for record in scoped
            if record.get("sha256") == candidate["sha256"]
            and record.get("source_page_url") == candidate["source_page_url"]
            and record.get("image_url") == candidate["image_url"]
            and record.get("match_status") == "verified"
            and record.get("rights_status") == "verified"
        ),
        None,
    )
    if approved_record:
        for field in (
            "candidate_id",
            "rights_holder",
            "license_name",
            "license_url",
            "attribution_text",
            "reuse_basis_type",
            "reuse_basis",
            "rights_evidence",
        ):
            candidate[field] = approved_record.get(field) or ""
    authorize = getattr(uploader, "authorize", None)
    if authorize:
        try:
            authorize(candidate)
        except PermissionError as exc:
            raise _Stop(_blocked_use(manifest_hash, key, evidence, exc)) from None
    if not candidate["sha256"]:
        raise _Stop(
            _finish(
                manifest_hash, key, "held", {"evidence": evidence}, hold_reason="no_candidate_found"
            )
        )
    return candidate, observed, authorize


def _obtain_file(
    item, latest, prior, candidate, observed, *, manifest_hash, key, evidence, file_lookup, uploader
):
    """A wiki file holding the candidate's bytes: reuse, recover or upload once."""
    filename = ""
    receipt_name = (prior or {}).get("filename") or ""
    receipt_sha = (prior or {}).get("sha256") or ""
    if receipt_name and receipt_sha == candidate["sha256"]:
        proven = _image_upload._proven_file(file_lookup, receipt_name, receipt_sha)
        if proven and proven.get("transient"):
            raise _Stop(
                _finish(
                    manifest_hash,
                    key,
                    "retryable",
                    {
                        "evidence": evidence,
                        "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                    },
                    hold_reason="source_unavailable",
                )
            )
        if proven and proven.get("filename"):
            filename = proven["filename"]
    named = observed.get("filename") or ""
    if not filename and named:
        looked = file_lookup(named)
        if looked.get("transient"):
            raise _Stop(
                _finish(
                    manifest_hash,
                    key,
                    "retryable",
                    {
                        "evidence": evidence,
                        "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                    },
                    hold_reason="source_unavailable",
                )
            )
        same_hash = bool(looked.get("sha256")) and looked.get("sha256") == candidate["sha256"]
        if looked.get("observed_file_status") == "verified" and same_hash:
            filename = looked.get("filename") or named
    if not filename:
        intent = (prior or {}).get("upload_intent")
        if intent:
            # An interrupted remote write must be reconciled, never blindly repeated.
            recover = getattr(uploader, "recover", None)
            _image_backfill_manifest._assert_apply_lease()
            if intent.get("sha256") != candidate["sha256"]:
                raise _Stop(
                    _finish(
                        manifest_hash,
                        key,
                        "held",
                        {"evidence": evidence},
                        hold_reason="upload_candidate_changed",
                    )
                )
            try:
                uploaded = recover(intent) if recover else None
            except PermissionError as exc:
                raise _Stop(_blocked_use(manifest_hash, key, evidence, exc)) from None
            except (OSError, TimeoutError, ConnectionError, WikiApiError):
                uploaded = None
            if (uploaded or {}).get("absent"):
                intent = None
            elif not uploaded or not uploaded.get("filename"):
                raise _Stop(
                    _finish(
                        manifest_hash,
                        key,
                        "retryable",
                        {
                            "evidence": evidence,
                            "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                        },
                        hold_reason=(uploaded or {}).get("error_code") or "upload_outcome_unknown",
                    )
                )
            else:
                filename = uploaded["filename"]
        if not intent:
            intent = dict(candidate)
            _remember(
                manifest_hash,
                key,
                "running",
                _receipt(
                    item,
                    latest,
                    evidence=evidence,
                    sha256=candidate["sha256"],
                    upload_intent=intent,
                    stage="uploading",
                ),
            )
            _image_backfill_manifest._assert_apply_lease()
            try:
                uploaded = uploader(candidate)
            except PermissionError as exc:
                raise _Stop(_blocked_use(manifest_hash, key, evidence, exc)) from None
            except (OSError, TimeoutError, ConnectionError):
                raise _Stop(
                    _finish(
                        manifest_hash,
                        key,
                        "retryable",
                        {
                            "evidence": evidence,
                            "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                        },
                        hold_reason="upload_failed",
                    )
                ) from None
            filename = (uploaded or {}).get("filename") or ""
        if filename:
            # Save the remote receipt before parsing or attempting an article edit.
            _remember(
                manifest_hash,
                key,
                "running",
                _receipt(
                    item,
                    latest,
                    evidence=evidence,
                    filename=filename,
                    sha256=candidate["sha256"],
                    stage="uploaded",
                ),
            )
    proven = _image_upload._proven_file(file_lookup, filename, candidate["sha256"])
    if filename and (not proven or proven.get("transient")):
        raise _Stop(
            _finish(
                manifest_hash,
                key,
                "retryable" if proven else "held",
                {"evidence": evidence},
                hold_reason="source_unavailable" if proven else "file_hash_mismatch",
            )
        )
    if not filename:
        raise _Stop(
            _finish(
                manifest_hash, key, "failed", {"evidence": evidence}, hold_reason="upload_failed"
            )
        )
    return filename


def _confirm_provenance(candidate, latest, filename, *, manifest_hash, key, evidence, uploader):
    confirm = getattr(uploader, "provenance", None)
    if confirm:
        try:
            record = confirm({**candidate, "page_title": latest["page_title"]}, filename)
        except PermissionError as exc:
            raise _Stop(_blocked_use(manifest_hash, key, evidence, exc)) from None
        if record != "written":
            raise _Stop(
                _finish(
                    manifest_hash,
                    key,
                    "held",
                    {"evidence": evidence, "filename": filename},
                    hold_reason=PROVENANCE_ERRORS[record],
                )
            )


def _reflect(
    item,
    latest,
    current,
    filename,
    candidate,
    observed,
    authorize,
    *,
    manifest_hash,
    key,
    evidence,
    reader,
    writer,
    file_lookup,
    renderer,
):
    """Write the photo into the article and verify the saved revision renders it."""
    try:
        edited = _image_photo_field.apply_photo_field(
            latest["wikitext"],
            filename,
            replace_missing=bool(current)
            and file_lookup(current).get("observed_file_status") == "missing",
        )
    except ValueError:
        return _finish(
            manifest_hash,
            key,
            "held",
            {"evidence": evidence},
            hold_reason="article_body_not_preserved",
        )
    _remember(
        manifest_hash,
        key,
        "running",
        _receipt(
            item,
            latest,
            evidence=evidence,
            filename=filename,
            sha256=candidate["sha256"],
            upload_result=filename,
            write_intent="set_photo",
            stage="reflecting",
            lock_until=0,
        ),
    )
    try:
        _image_backfill_manifest._assert_apply_lease()
        if authorize:
            authorize(candidate)
        saved = writer(latest["page_title"], edited["wikitext"], latest["revision_id"])
    except PermissionError as exc:
        return _blocked_use(manifest_hash, key, evidence, exc)
    except WikiApiError as exc:
        if not _conflict(exc):
            raise
        latest = reader(item.get("page_id"), item.get("page_title"))
        if (
            latest.get("product_id")
            and item.get("product_id")
            and latest["product_id"] != item["product_id"]
        ):
            return _finish(
                manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate"
            )
        retry_observed = dict(latest.get("observed") or observed)
        retry_match = _image_judgment.judge_product_match(
            _image_judgment.identity_from(
                latest.get("product") or {}, latest.get("page_title") or ""
            ),
            retry_observed,
        )
        retry_rights = _image_judgment.judge_rights(retry_observed)
        if retry_match["match_status"] != "verified" or retry_rights["rights_status"] != "verified":
            return _finish(
                manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate"
            )
        current = _image_photo_field.photo_value(latest.get("wikitext") or "")
        if current and not _image_upload._same_filename(current, filename):
            file_lookup(current)
            if current:
                return _finish(
                    manifest_hash,
                    key,
                    "held",
                    {"evidence": evidence},
                    hold_reason="existing_photo_preserved",
                )
        if _image_photo_field.photo_value(latest.get("wikitext") or "").replace(
            "_", " "
        ) == filename.replace("_", " "):
            saved = {
                "revision_id": latest.get("revision_id"),
                "wikitext": latest.get("wikitext"),
                "page_title": latest.get("page_title"),
            }
        else:
            try:
                edited = _image_photo_field.apply_photo_field(
                    latest["wikitext"], filename, replace_missing=bool(current)
                )
            except ValueError:
                return _finish(
                    manifest_hash,
                    key,
                    "held",
                    {"evidence": evidence},
                    hold_reason="article_body_not_preserved",
                )
            _image_backfill_manifest._assert_apply_lease()
            try:
                if authorize:
                    authorize(candidate)
            except PermissionError as exc:
                return _blocked_use(manifest_hash, key, evidence, exc)
            saved = writer(latest["page_title"], edited["wikitext"], latest["revision_id"])
    proven = _image_upload._proven_file(file_lookup, filename, candidate["sha256"])
    confirmed = (
        filename
        and _image_photo_field.photo_value(saved.get("wikitext") or "").replace("_", " ")
        == filename.replace("_", " ")
        and proven
        and not proven.get("transient")
        and filename in (renderer(saved.get("wikitext") or "") or "")
    )
    if confirmed:
        _record_verified_reflection(
            item, latest, filename, candidate["sha256"], saved.get("revision_id")
        )
    failure = "" if confirmed else "render_unverified"
    if not proven:
        failure = "file_hash_mismatch"
    elif proven.get("transient"):
        failure = "source_unavailable"
    _remember(
        manifest_hash,
        key,
        "complete" if confirmed else "held",
        _receipt(
            item,
            latest,
            evidence=evidence,
            filename=filename,
            sha256=candidate["sha256"],
            revision_id=saved.get("revision_id"),
            last_revision_id=saved.get("revision_id"),
            stage="complete" if confirmed else "held",
            hold_reason=failure,
            write_intent="set_photo",
        ),
    )
    return {
        "target_key": key,
        "applied": bool(confirmed),
        "revision_id": saved.get("revision_id"),
        "filename": filename if confirmed else "",
        "hold_reason": failure,
    }


def _apply_one(item, *, key, manifest_hash, reader, writer, file_lookup, renderer, uploader):
    stored = _owned_candidates(
        item.get("owner") or "",
        item.get("product_id") or "",
        item.get("account_id") or "",
        item.get("wiki_id") or "",
    )
    evidence = _image_backfill_manifest._item_evidence(item, stored)
    prior = _prior_payload(manifest_hash, key)
    latest = reader(item.get("page_id"), item.get("page_title"))
    run = dict(manifest_hash=manifest_hash, key=key, evidence=evidence)
    try:
        _check_target(item, latest, prior, **run, file_lookup=file_lookup, renderer=renderer)
        current = _keep_existing_photo(item, latest, **run, file_lookup=file_lookup)
        candidate, observed, authorize = _choose_candidate(
            item, latest, stored, **run, uploader=uploader
        )
        filename = _obtain_file(
            item,
            latest,
            prior,
            candidate,
            observed,
            **run,
            file_lookup=file_lookup,
            uploader=uploader,
        )
        _confirm_provenance(candidate, latest, filename, **run, uploader=uploader)
        return _reflect(
            item,
            latest,
            current,
            filename,
            candidate,
            observed,
            authorize,
            **run,
            reader=reader,
            writer=writer,
            file_lookup=file_lookup,
            renderer=renderer,
        )
    except _Stop as stop:
        return stop.result


def _stored_identity(principal, candidate):
    """Identity from the server's own job row. Nothing the caller supplied is consulted."""
    scope = (principal.username, principal.account_id, principal.wiki_id)
    job_id = candidate.get("acquisition_job_id")
    with read_connection() as conn:
        if conn is None:
            return None
        row = conn.execute(
            f"""SELECT selected_json,page_title FROM image_jobs WHERE owner=? AND account_id=?
            AND wiki_id=? AND {"job_id" if job_id else "product_id"}=? AND merged_into IS NULL""",
            (*scope, job_id or candidate.get("product_id") or ""),
        ).fetchone()
    if not row:
        return None
    identity = _loads(row["selected_json"], {}).get("identity")
    return (
        identity
        if isinstance(identity, dict) and identity
        else _image_judgment.identity_from({}, row["page_title"])
    )


def _recheck_observed(candidate, identity):
    url = candidate.get("source_page_url") or ""
    unavailable = {"match_status": "unavailable", "reason_code": "source_unavailable"}
    lost = {
        "match_status": "needs_review",
        "reason_code": "image_not_on_source",
        "evidence": "최신 출처에서 이 이미지와 제품의 연결을 찾지 못했습니다.",
    }
    try:
        fetched = _image_acquisition.default_html_fetcher(url)
    except (OSError, TimeoutError, ConnectionError, ValueError):
        return unavailable
    status = fetched.get("status")
    if status in {404, 410}:
        return lost
    if status not in (None, 200):
        return {**unavailable, "http_status": status}
    page = fetched.get("url") or url
    target = _image_extract._accept_url(page, candidate.get("image_url"))
    observed = next(
        (
            item
            for item in _image_sources.source_candidates(fetched.get("text") or "", page, identity)
            if item["image_url"] == target
        ),
        None,
    )
    return _image_judgment.judge_product_match(identity, observed) if observed else lost


def _without_time(recheck):
    return {key: value for key, value in recheck.items() if key != "checked_at"}


def recheck_product(principal, candidate):
    """Judge the stored identity against the live source's evidence for this exact image."""
    identity = _stored_identity(principal, candidate)
    judged = (
        _recheck_observed(candidate, identity)
        if identity
        else {"match_status": "needs_review", "reason_code": "product_identity_missing"}
    )
    result = {
        **judged,
        "checked_at": _now(),
        "source_page_url": candidate.get("source_page_url") or "",
        "image_url": candidate.get("image_url") or "",
    }
    if candidate.get("candidate_id"):
        scope = (
            candidate["candidate_id"],
            principal.username,
            principal.account_id,
            principal.wiki_id,
        )
        where = "WHERE candidate_id=? AND owner=? AND account_id=? AND wiki_id=?"
        with connect() as conn:
            with transaction(conn):
                row = conn.execute(
                    f"SELECT product_recheck_json FROM image_candidates {where}", scope
                ).fetchone()
                # A repeated judgment is not new evidence and leaves the record alone.
                if row and _without_time(_loads(row[0], {})) != _without_time(result):
                    conn.execute(
                        f"UPDATE image_candidates SET product_recheck_json=? {where}",
                        (_json(result), *scope),
                    )
    return result


def _bound_item(item, execution):
    if not execution:
        return item
    account = item.get("account_id") or ""
    wiki = item.get("wiki_id") or ""
    if (account and account != execution["account_id"]) or (wiki and wiki != execution["wiki_id"]):
        return {**item, "_context_mismatch": True}
    return {
        **item,
        "account_id": execution["account_id"],
        "wiki_id": execution["wiki_id"],
        "owner": execution["owner"],
    }


def _coverage(manifest_hash, items):
    rows = []
    with connect() as conn:
        _image_jobs.ensure(conn)
        for item in items:
            key = _image_backfill_manifest._report_key(item)
            prior = _image_backfill_manifest._checkpoint(conn, manifest_hash, key)
            saved = _loads(prior["result_json"], {}) if prior else {}
            rows.append(
                {
                    "target_key": key,
                    "state": prior["state"] if prior else "pending",
                    "hold_reason": saved.get("hold_reason") or "",
                    "filename": saved.get("filename") or "",
                }
            )
    return rows


def apply_manifest(
    manifest,
    *,
    reader,
    writer,
    file_lookup,
    renderer,
    uploader,
    resume=False,
    batch=None,
    execution=None,
):
    """Re-check every claim. The manifest is not evidence of rights or product match."""
    expected = manifest.get("manifest_hash")
    if (
        not expected
        or _image_backfill_manifest.canonical_manifest(manifest)["manifest_hash"] != expected
    ):
        raise AppError("manifest_hash_mismatch")
    batch = settings.PHOTO_BACKFILL_BATCH if batch is None else batch
    results = []
    processed = 0
    items = list(manifest.get("items") or [])
    for raw in items:
        if processed >= batch:
            break
        item = _bound_item(raw, execution)
        key = _image_backfill_manifest._report_key(item)
        with connect() as conn:
            _image_jobs.ensure(conn)
            prior = _image_backfill_manifest._checkpoint(conn, expected, key)
        if item.get("_context_mismatch"):
            saved = _loads(prior["result_json"], {}) if prior else {}
            if (
                prior
                and prior["state"] == "held"
                and saved.get("hold_reason") == "account_context_mismatch"
            ):
                continue
            results.append(
                _finish(
                    expected,
                    key,
                    "held",
                    {"evidence": _image_backfill_manifest._item_evidence(item, [])},
                    hold_reason="account_context_mismatch",
                )
            )
            processed += 1
            continue
        if key.startswith("unidentified:"):
            evidence = _image_backfill_manifest._item_evidence(item, [])
            saved = _loads(prior["result_json"], {}) if prior else {}
            if prior and prior["state"] == "held" and saved.get("evidence") == evidence:
                continue
            results.append(
                _finish(
                    expected,
                    key,
                    "held",
                    {"evidence": evidence},
                    hold_reason="ambiguous_target",
                )
            )
            processed += 1
            continue
        if prior and prior["state"] == "complete":
            results.append({"target_key": key, "skipped": "already_complete"})
            continue
        stored = _owned_candidates(
            item.get("owner") or "",
            item.get("product_id") or "",
            item.get("account_id") or "",
            item.get("wiki_id") or "",
        )
        evidence = _image_backfill_manifest._item_evidence(item, stored)
        saved = _loads(prior["result_json"], {}) if prior else {}
        if prior and prior["state"] in {"held", "failed"} and saved.get("evidence") == evidence:
            continue
        if prior and prior["state"] == "retryable" and (saved.get("next_retry_at") or 0) > _now():
            continue
        lease = _image_backfill_manifest._claim_apply(item, expected, key, prior)
        if not lease:
            results.append({"target_key": key, "skipped": "locked"})
            continue
        processed += 1
        stopped = Event()
        pulse = Thread(target=_pulse_apply, args=(lease, stopped), daemon=True)
        context_token = _image_backfill_manifest._APPLY_LEASE.set(lease)
        pulse.start()
        try:
            outcome = _apply_one(
                item,
                key=key,
                manifest_hash=expected,
                reader=reader,
                writer=writer,
                file_lookup=file_lookup,
                renderer=renderer,
                uploader=uploader,
            )
        finally:
            stopped.set()
            pulse.join()
            _image_backfill_manifest._APPLY_LEASE.reset(context_token)
            with connect() as conn:
                conn.execute("DELETE FROM photo_apply_leases WHERE scope=? AND token=?", lease)
        results.append(outcome)
    return {"results": results, "processed": processed, "coverage": _coverage(expected, items)}
