"""Bounded document image acquisition and progress."""

from __future__ import annotations

import time

import app.images.authority as _image_authority
import app.images.candidates as _image_candidates
import app.images.candidates_store as _candidate_store
import app.images.evaluation as _image_evaluation
import app.images.jobs as _image_jobs
import app.images.judgment as _image_judgment
import app.images.photo_field as _image_photo_field
import app.images.runtime as _image_runtime
import app.images.sources as _image_sources
import app.images.upload as _image_upload
import app.images.views as _image_views
from app.core.config import settings
from app.core.errors import AppError
from app.core.hashing import canonical_json as _json
from app.core.hashing import digest as _digest
from app.core.jsonutil import loads as _loads
from app.core.principal import DraftPrincipal
from app.core.timeutil import now as _now
from app.integrations.http import FetchError, build_public_session
from app.integrations.source_fetch import fetch_page as fetch
from app.integrations.source_fetch import is_challenge_response
from app.products import identity_aliases
from app.products.normalize import canonical_product_id
from app.storage.db import connect

CHALLENGE_REASON = "remote_block"


def _refresh_limited(stage):
    """Recompute from recorded URLs, so a later full pass clears an earlier budget stop."""
    stage["limited"] = any(
        query.get("result") == "budget_limited"
        or (query.get("candidate_count") or 0) > (query.get("validated_count") or 0)
        for query in _image_views.latest_queries(stage).values()
    )


class Budget:
    def __init__(self, lookups, timeout):
        self.left = lookups
        self.deadline = time.monotonic() + timeout

    def allow(self):
        if self.left <= 0 or time.monotonic() > self.deadline:
            return False
        self.left -= 1
        return True


def _search_complete(stages, *, external_required):
    if not stages["wiki_file"]["performed"] or stages["wiki_file"]["limited"]:
        return False
    if not external_required:
        return False
    return all(_image_views.stage_done(stages[name]) for name in _image_views.STAGES[1:])


def _failure_for(match, rights, file_status, upload_status, search_complete, selected, stages=None):
    if (
        selected
        and match == "verified"
        and rights == "verified"
        and file_status in {"verified", "ready"}
    ):
        return ""
    if upload_status in {"failed", "upload_outcome_unknown"}:
        return "upload_failed"
    if match == "rejected":
        return "model_mismatch"
    if rights == "needs_review" and match == "verified":
        return "rights_unverified"
    if file_status == "unavailable" or rights == "source_unavailable":
        return "source_unavailable"
    if search_complete:
        return "no_candidate_found"
    if stages is not None and _image_views.search_progress(stages, False) == "partial":
        return ""
    return "search_not_performed"


def retry_schedule(reason, attempts, now):
    return _image_runtime.retry_policy(reason, attempts, now=now)["next_retry_at"]


def open_for_document(principal, snapshot, product):
    product = product or {}
    if not isinstance(product, dict):
        raise AppError("invalid_product_identity")

    product = dict(product)
    if not product.get("product_id"):
        product["product_id"] = (
            canonical_product_id(
                product.get("category", ""),
                product.get("manufacturer", ""),
                product.get("model", ""),
            )
            or ""
        )
    title = snapshot.page_title
    page_id = snapshot.page_id if type(getattr(snapshot, "page_id", None)) is int else None
    key = _image_jobs.target_key(page_id=page_id, title=title)
    account, wiki, owner = principal.account_id, principal.wiki_id, principal.username
    review = 0 if account and wiki and (page_id or title) else 1
    now = _now()
    with connect() as conn:
        _image_jobs.ensure(conn)
        if page_id:
            previous = _image_jobs.job_id_for(
                account, wiki, owner, _image_jobs.target_key(title=title)
            )
            old = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (previous,)).fetchone()
            jid = _image_jobs.insert_job_row(
                conn,
                account_id=account,
                wiki_id=wiki,
                owner=owner,
                key=key,
                product_id=str(product.get("product_id") or ""),
                title=title,
                page_id=page_id,
                review=review,
                created_at=now,
            )
            if old and old["job_id"] != jid and not old["merged_into"]:
                conn.execute(
                    "UPDATE image_jobs SET merged_into=?, updated_at=? WHERE job_id=?",
                    (jid, now, old["job_id"]),
                )
                conn.execute(
                    """UPDATE image_jobs SET stages_json=?, selected_json=?, match_status=?,
                       rights_status=?, file_status=?, wiki_filename=?, failure_reason=?,
                       lock_json=?, attempts=?, next_retry_at=? WHERE job_id=? AND selected_json=?""",
                    (
                        old["stages_json"],
                        old["selected_json"],
                        old["match_status"],
                        old["rights_status"],
                        old["file_status"],
                        old["wiki_filename"],
                        old["failure_reason"],
                        old["lock_json"],
                        old["attempts"],
                        old["next_retry_at"],
                        jid,
                        _json({"candidates": []}),
                    ),
                )
        else:
            jid = _image_jobs.insert_job_row(
                conn,
                account_id=account,
                wiki_id=wiki,
                owner=owner,
                key=key,
                product_id=str(product.get("product_id") or ""),
                title=title,
                page_id=None,
                review=review,
                created_at=now,
            )
        conn.execute(
            "UPDATE image_jobs SET base_revision_id=COALESCE(base_revision_id, ?), page_title=? WHERE job_id=?",
            (snapshot.revision_id, title, jid),
        )
        row = _image_jobs.fetch_job_row(conn, jid)
        product_id = product.get("product_id") or ""
        if (
            product_id
            and row["product_id"]
            and not identity_aliases.same_product(conn, owner, row["product_id"], product_id)
        ):
            raise AppError("image_product_identity_conflict")
        if product_id and not row["product_id"]:
            conn.execute("UPDATE image_jobs SET product_id=? WHERE job_id=?", (product_id, jid))
            row = _image_jobs.fetch_job_row(conn, jid)
        selected = _loads(row["selected_json"], {"candidates": []})
        selected["identity"] = _image_judgment.identity_from(product, title)
        if product.get("manufacturer"):
            selected["identity"]["manufacturer"] = str(product["manufacturer"])
        _reuse_candidates(conn, row, selected)
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (_json(selected), jid),
        )
        _image_jobs.append_event(
            conn,
            source_ref=f"open:{jid}:{snapshot.revision_id}",
            kind="opened",
            owner=owner,
            job_id=jid,
            account_id=account,
            wiki_id=wiki,
            product_id=str(product.get("product_id") or ""),
            title=title,
            page_id=page_id,
            base_revision_id=snapshot.revision_id,
            payload={"target_key": key},
        )
    return jid


def _reuse_candidates(conn, row, selected):
    """Attach stored image candidates without promoting an unverified rights decision."""
    tables = {item[0] for item in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "image_candidates" not in tables or not row["product_id"]:
        return
    known = {
        item.get("sha256") or item.get("image_url") for item in selected.get("candidates") or []
    }
    stored = conn.execute(
        "SELECT * FROM image_candidates WHERE owner=? AND product_id=?",
        (row["owner"], row["product_id"]),
    ).fetchall()
    for candidate in stored:
        key = candidate["sha256"] or candidate["image_url"]
        if key in known:
            continue
        data = dict(candidate)
        if (data.get("account_id") and data["account_id"] != row["account_id"]) or (
            data.get("wiki_id") and data["wiki_id"] != row["wiki_id"]
        ):
            continue
        scoped = bool(
            data.get("account_id")
            and data.get("wiki_id")
            and data.get("account_id") == row["account_id"]
            and data.get("wiki_id") == row["wiki_id"]
        )
        selected.setdefault("candidates", []).append(
            {
                "candidate_id": candidate["candidate_id"],
                "image_url": candidate["image_url"],
                "source_page_url": candidate["source_page_url"],
                "sha256": candidate["sha256"] or "",
                "rights_status": (candidate["rights_status"] or "needs_review")
                if scoped
                else "needs_review",
                "match_status": (candidate["match_status"] or "needs_review")
                if scoped
                else "needs_review",
                "wiki_scoped": scoped,
                "migration_review": not scoped,
                "rights_holder": candidate["rights_holder"],
                "reuse_basis": candidate["reuse_basis"],
                "reuse_basis_type": candidate["reuse_basis_type"],
                "license_name": candidate["license_name"],
                "license_url": candidate["license_url"],
                "attribution_text": candidate["attribution_text"],
                "reused": True,
            }
        )
        known.add(key)


def _save_judgment(conn, row, observed, identity, stage):
    _image_runtime.assert_active_lease()
    match = _image_judgment.judge_product_match(identity, observed)
    rights = _image_judgment.judge_rights({**observed, "source_kind": stage})
    shared_products = set()
    if observed.get("sha256"):
        for other in conn.execute(
            "SELECT product_id,selected_json FROM image_jobs WHERE owner=? AND account_id=? AND wiki_id=? AND product_id<>?",
            (row["owner"], row["account_id"], row["wiki_id"], row["product_id"]),
        ):
            if any(
                c.get("sha256") == observed["sha256"]
                for c in _loads(other["selected_json"], {}).get("candidates", [])
            ):
                shared_products.add(other["product_id"])
        for other in conn.execute(
            "SELECT product_id FROM image_candidates WHERE owner=? AND account_id=? AND wiki_id=? AND product_id<>? AND sha256=?",
            (
                row["owner"],
                row["account_id"],
                row["wiki_id"],
                row["product_id"],
                observed["sha256"],
            ),
        ):
            shared_products.add(other["product_id"])
    if shared_products:
        match = {
            "match_status": "needs_review",
            "failure_reason": "",
            "reason_code": "shared_photo_requires_review",
            "evidence": "Same image bytes are associated with other scoped product models",
            "comparisons": [{"field": "shared_products", "observed": sorted(shared_products)}],
        }
    candidate_id = (
        "discovered_"
        + _digest(
            [row["job_id"], observed.get("source_page_url") or "", observed.get("image_url") or ""]
        )[:24]
    )

    reviewed = _image_authority.current_review(
        DraftPrincipal(row["owner"], row["wiki_id"], 0, row["account_id"]),
        {**observed, "candidate_id": candidate_id, "product_id": row["product_id"]},
    )
    if reviewed and reviewed["kind"] != "published_license" and match["match_status"] == "verified":
        rights = {
            "rights_status": "verified",
            "failure_reason": "",
            "evidence": _image_authority.REVIEWED_EVIDENCE + reviewed["evidence_id"],
        }
        observed = {
            **observed,
            "rights_holder": reviewed["metadata"]["rights_holder"],
            "reuse_basis_type": reviewed["kind"],
            "reuse_basis": reviewed["evidence_id"],
            "attribution_text": reviewed["metadata"]["attribution"],
            "license_name": "Written permission",
            "license_url": "",
        }
    file_status = observed.get("observed_file_status") or ""
    selected = _loads(row["selected_json"], {"candidates": []})
    candidate = {
        "stage": stage,
        "image_url": observed.get("image_url") or "",
        "source_page_url": observed.get("source_page_url") or "",
        "filename": observed.get("filename") or "",
        "sha256": observed.get("sha256") or "",
        "rights_holder": observed.get("rights_holder") or "",
        "reuse_basis": observed.get("reuse_basis") or "",
        "reuse_basis_type": observed.get("reuse_basis_type") or "",
        "license_name": observed.get("license_name") or "",
        "license_url": observed.get("license_url") or "",
        "attribution_text": observed.get("attribution_text") or "",
        "match_status": match["match_status"],
        "rights_status": rights["rights_status"],
        "file_status": file_status,
        "evidence": match["evidence"],
        "rights_evidence": rights["evidence"],
        "fetched": True,
        "file_validation": observed.get("file_validation") or {},
        "byte_error": observed.get("byte_error") or "",
        "quality_hints": observed.get("quality_hints") or [],
        "extraction_sources": observed.get("extraction_sources") or [],
    }

    candidate.update(
        candidate_id="discovered_"
        + _digest([row["job_id"], candidate["source_page_url"], candidate["image_url"]])[:24],
        product_id=row["product_id"],
        source_type=stage,
        product_match=match,
        rights_validation=rights,
        status="needs_review",
        selection_reason="Independent file, product and rights gates required",
    )
    candidate["quality_score"] = _image_evaluation.evaluate_candidate(candidate)
    previous = selected.get("selected")
    if not previous or previous.get("image_url") != candidate["image_url"]:
        previous = next(
            (
                item
                for item in selected.get("candidates", [])
                if item.get("image_url") == candidate["image_url"]
                and item.get("source_page_url") == candidate["source_page_url"]
            ),
            None,
        )
    if previous and candidate["image_url"] and previous.get("image_url") == candidate["image_url"]:
        selected.pop("selected", None)
        if (
            previous.get("sha256")
            and candidate["sha256"]
            and previous["sha256"] != candidate["sha256"]
        ):
            file_status = "invalid"
            candidate["file_status"] = file_status
            candidate["file_validation"] = {
                **candidate["file_validation"],
                "result": "image_changed",
                "expected_sha256": previous["sha256"],
            }
            _image_jobs.append_event(
                conn,
                source_ref=f"image-changed:{row['job_id']}:{previous['sha256']}:{candidate['sha256']}",
                kind="image_changed",
                owner=row["owner"],
                job_id=row["job_id"],
                account_id=row["account_id"],
                wiki_id=row["wiki_id"],
                payload={
                    "previous_sha256": previous["sha256"],
                    "sha256": candidate["sha256"],
                    "image_url": candidate["image_url"],
                },
            )
        if (previous.get("file_validation") or {}).get("result") == "image_changed":
            file_status = "invalid"
            candidate["file_status"] = file_status
            candidate["file_validation"] = {
                **candidate["file_validation"],
                "result": "image_changed",
                "expected_sha256": previous["file_validation"].get("expected_sha256"),
            }
    if stage != "wiki_file" and candidate["image_url"]:
        _candidate_store.save_discovered_candidate(conn, row, candidate)
    retained = [
        item
        for item in selected.get("candidates", [])
        if (item.get("image_url"), item.get("source_page_url"))
        != (candidate["image_url"], candidate["source_page_url"])
    ]
    retained.append(candidate)
    selected["candidates"] = sorted(retained, key=lambda item: -(item.get("quality_score") or 0))
    acceptable = (
        match["match_status"] == "verified"
        and rights["rights_status"] == "verified"
        and file_status in {"verified", "ready"}
    )
    if acceptable and (
        not selected.get("selected")
        or candidate["quality_score"] >= (selected["selected"].get("quality_score") or 0)
    ):
        selected["selected"] = candidate
        filename = observed.get("filename") or row["wiki_filename"]
        match_status, rights_status = "verified", "verified"
        failure = ""
    else:
        filename = row["wiki_filename"]
        # A page's menu or related-product image must not reject the page's other candidates.
        all_rejected = all(
            item.get("match_status") == "rejected" for item in selected["candidates"]
        )
        match_status = (
            "rejected"
            if all_rejected
            else "needs_review"
            if row["match_status"] == "rejected"
            else row["match_status"]
        )
        rights_status = (
            rights["rights_status"]
            if rights["failure_reason"] == "rights_unverified"
            else row["rights_status"]
        )
        failure = (
            (match["failure_reason"] if all_rejected else "")
            or rights["failure_reason"]
            or ("" if row["failure_reason"] == "model_mismatch" else row["failure_reason"])
        )
    if selected.get("selected"):
        current = selected["selected"]
        match_status, rights_status = current["match_status"], current["rights_status"]
        file_status = current.get("file_status") or file_status
        failure = ""
    if file_status:
        conn.execute(
            "UPDATE image_jobs SET file_status=? WHERE job_id=?", (file_status, row["job_id"])
        )
    conn.execute(
        """UPDATE image_jobs SET selected_json=?, match_status=?, rights_status=?, wiki_filename=?,
           failure_reason=?, updated_at=? WHERE job_id=?""",
        (_json(selected), match_status, rights_status, filename, failure, _now(), row["job_id"]),
    )


def prepare_probe(job_id, snapshot, product, *, file_lookup=None, budget=None):
    file_lookup = file_lookup or _image_upload.default_file_lookup
    budget = budget or Budget(
        settings.PHOTO_PREPARE_MAX_LOOKUPS, settings.PHOTO_PREPARE_TIMEOUT_SEC
    )
    identity = _image_judgment.identity_from(product, snapshot.page_title)
    if isinstance(product, dict) and product.get("manufacturer"):
        identity["manufacturer"] = str(product["manufacturer"])
    official = bool(isinstance(product, dict) and product.get("official_source_url"))
    with connect() as conn:
        _image_jobs.ensure(conn)
        row = _image_jobs.fetch_job_row(conn, job_id)
        stages = _loads(row["stages_json"], _image_views.empty_stages())
        filename = _image_photo_field.photo_value(snapshot.wikitext or "")
        if not budget.allow():
            stages["wiki_file"]["limited"] = True
        else:
            stages["wiki_file"]["performed"] = True
            observed = {"observed_file_status": "missing", "filename": filename}
            if filename:
                try:
                    observed = dict(file_lookup(filename) or {})
                except (OSError, TimeoutError, ConnectionError):
                    observed = {
                        "observed_file_status": "unavailable",
                        "transient": True,
                        "filename": filename,
                    }
                observed.setdefault(
                    "observed_file_status", observed.get("file_status") or "unavailable"
                )
                if observed.get("transient"):
                    observed["observed_file_status"] = "unavailable"
            stages["wiki_file"]["queries"].append(
                {
                    "filename": filename,
                    "file_status": observed.get("observed_file_status"),
                    "at": _now(),
                }
            )
            if filename and observed.get("observed_file_status") == "verified":
                _save_judgment(
                    conn, _image_jobs.fetch_job_row(conn, job_id), observed, identity, "wiki_file"
                )
        # No official URL: leave external stages unperformed. A time limit is not completion.
        row = _image_jobs.fetch_job_row(conn, job_id)
        complete = _search_complete(stages, external_required=official)
        reason = _failure_for(
            row["match_status"],
            row["rights_status"],
            row["file_status"],
            row["upload_status"],
            complete,
            _loads(row["selected_json"], {}).get("selected"),
            stages,
        )
        if not official and not _loads(row["selected_json"], {}).get("selected"):
            complete = False
            if _image_views.search_progress(stages, False) == "not_started":
                reason = "search_not_performed"
        conn.execute(
            """UPDATE image_jobs SET stages_json=?, search_complete=?, failure_reason=?,
               next_retry_at=?, updated_at=? WHERE job_id=?""",
            (
                _json(stages),
                int(complete),
                reason,
                retry_schedule(reason, row["attempts"], _now()),
                _now(),
                job_id,
            ),
        )
    return _image_views.public_job(job_id)


def default_html_fetcher(url):
    """Read a page, or raise ConnectionError. A bot challenge is never returned as a page."""
    try:
        with build_public_session() as session:
            result = fetch(url, session=session, max_bytes=2 * 1024 * 1024)
    except FetchError as exc:
        raise ConnectionError(exc.code) from exc
    if is_challenge_response(result):
        raise ConnectionError(CHALLENGE_REASON)
    return {"url": result.url, "status": result.status, "text": result.text}


def _commit_progress(conn, job_id, stages):
    """Commit the candidates and the progress that produced them, then free the write lock."""

    conn.execute(
        "UPDATE image_jobs SET stages_json=?, updated_at=? WHERE job_id=?",
        (_json(stages), _now(), job_id),
    )
    # Holding the write lock here, a stale worker cannot commit past a newer lease.
    _image_runtime.assert_active_lease()
    conn.commit()


def _reconcile_intent(uploader, pending, selected):
    recover = getattr(uploader, "recover", None)
    if not pending or not recover:
        return None
    try:
        return recover(pending)
    except PermissionError:
        # A superseded intent that can no longer be checked stays blocked for an operator.
        if pending.get("sha256") == selected.get("sha256"):
            raise
        return None


def image_bytes(url, referer=""):
    return _image_judgment.fetch_from_page(_image_candidates.fetch_external_image, url, referer)


def acquire(
    job_id,
    sources,
    *,
    fetcher,
    identity,
    upload=False,
    uploader=None,
    file_lookup=None,
    image_fetcher=None,
):
    run_id, token = _image_runtime.begin(job_id)
    context_token = _image_runtime.ACTIVE_LEASE.set((job_id, token))
    try:
        result = _acquire(
            job_id,
            sources,
            fetcher=fetcher,
            identity=identity,
            upload=upload,
            uploader=uploader,
            file_lookup=file_lookup,
            image_fetcher=image_fetcher,
        )
    except Exception as exc:
        _image_runtime.finish(job_id, run_id, token, error=getattr(exc, "code", type(exc).__name__))
        raise
    finally:
        _image_runtime.ACTIVE_LEASE.reset(context_token)
    _image_runtime.finish(job_id, run_id, token, result)
    return {
        **_image_views.public_job(job_id),
        "operation_requests": result.get("operation_requests", 0),
    }


def _acquire(
    job_id,
    sources,
    *,
    fetcher,
    identity,
    upload=False,
    uploader=None,
    file_lookup=None,
    image_fetcher=None,
):
    file_lookup = file_lookup or _image_upload.default_file_lookup
    image_fetcher = image_fetcher or image_bytes
    sources = sources or []
    with connect() as conn:
        _image_jobs.ensure(conn)
        row = _image_jobs.fetch_job_row(conn, job_id)
        stages = _loads(row["stages_json"], _image_views.empty_stages())
        downloaded = 0
        budget = Budget(settings.PHOTO_ACQUIRE_MAX_REQUESTS, settings.PHOTO_ACQUIRE_TIMEOUT_SEC)
        image_cache = {}
        for previous in _loads(row["selected_json"], {}).get("candidates", []):
            check = previous.get("file_validation") or {}
            if (
                check.get("result") == "http_not_found"
                and check.get("checked_at", 0) + settings.PHOTO_NOT_FOUND_RECHECK_SEC > _now()
            ):
                image_cache[previous.get("image_url")] = (
                    None,
                    {
                        "status": "failed",
                        "error_code": "source_blocked",
                        "file_validation": {**check, "cached_failure": True},
                    },
                )
        raw_image_fetcher = image_fetcher

        def cached_fetch(url, referer=""):
            if url not in image_cache:
                image_cache[url] = _image_judgment.fetch_from_page(raw_image_fetcher, url, referer)
            return image_cache[url]

        image_fetcher = cached_fetch
        for source in sources:
            if not isinstance(source, dict) or not str(source.get("url") or "").strip():
                continue
            kind = (
                source.get("kind")
                if source.get("kind") in _image_views.STAGES
                else "commons_external"
            )
            if not budget.allow():
                stages[kind]["limited"] = True
                stages[kind]["queries"].append(
                    {"url": source["url"], "result": "budget_limited", "at": _now()}
                )
                _commit_progress(conn, job_id, stages)
                continue
            try:
                fetched = fetcher(str(source["url"]))
            except (OSError, TimeoutError, ConnectionError, ValueError):
                stages[kind]["performed"] = True
                stages[kind]["queries"].append(
                    {"url": source["url"], "result": "source_unavailable", "at": _now()}
                )
                _commit_progress(conn, job_id, stages)
                continue
            observations = (
                _image_sources.source_candidates(
                    fetched.get("text") or "", fetched.get("url") or source["url"], identity
                )
                if fetched.get("status") in (None, 200)
                else []
            )
            observations = _image_judgment.prioritize_extracted(observations, identity)
            remaining = max(0, settings.PHOTO_MAX_CANDIDATES - downloaded)
            if len(observations) > remaining:
                stages[kind]["limited"] = True
            query = {
                "url": fetched.get("url") or source["url"],
                "source_url": source["url"],
                "status": fetched.get("status"),
                "at": _now(),
                "candidate_count": len(observations),
                "validated_count": 0,
                "finished": False,
            }
            stages[kind]["queries"].append(query)
            _commit_progress(conn, job_id, stages)
            for observed in observations[:remaining]:
                if observed["image_url"] not in image_cache and not budget.allow():
                    stages[kind]["limited"] = True
                    break
                observed["source_kind"] = kind
                _image_judgment.validate_observation(observed, image_fetcher)
                downloaded += 1
                _save_judgment(
                    conn, _image_jobs.fetch_job_row(conn, job_id), observed, identity, kind
                )
                query["validated_count"] += 1
                _commit_progress(conn, job_id, stages)
            stages[kind]["performed"] = True
            query["finished"] = True
            _refresh_limited(stages[kind])
            _image_jobs.append_event(
                conn,
                source_ref=f"fetch:{job_id}:{_digest(source['url'])[:16]}",
                kind="source_fetched",
                owner=row["owner"],
                job_id=job_id,
                account_id=row["account_id"],
                wiki_id=row["wiki_id"],
                payload={"url": fetched.get("url") or source["url"], "stage": kind},
            )
            _commit_progress(conn, job_id, stages)
        row = _image_jobs.fetch_job_row(conn, job_id)
        selected = _loads(row["selected_json"], {}).get("selected")
        upload_status = row["upload_status"]
        filename = row["wiki_filename"]
        if upload:
            _image_runtime.assert_active_lease()
            if (
                not selected
                or selected["match_status"] != "verified"
                or selected["rights_status"] != "verified"
            ):
                upload_status = "blocked"
            else:
                authorize = getattr(uploader, "authorize", None)
                if authorize:
                    authorize(selected)
                data = _loads(row["selected_json"], {})
                pending = data.get("upload_intent")
                proven = (
                    _image_upload.proven_file(file_lookup, filename, selected.get("sha256"))
                    if filename
                    else None
                )
                complete = bool(proven and proven.get("filename"))
                recovered = None if complete else _reconcile_intent(uploader, pending, selected)
                # A proven absent write leaves nothing to reconcile, so the intent is replaced.
                if (recovered or {}).get("absent"):
                    pending = None
                if complete:
                    upload_status = "recovered"
                elif pending:
                    if pending.get("sha256") != selected.get("sha256"):
                        upload_status = "blocked"
                    else:
                        recovered_name = (recovered or {}).get("filename") or ""
                        proven = _image_upload.proven_file(
                            file_lookup, recovered_name, selected.get("sha256")
                        )
                        filename = (
                            proven.get("filename") if proven and proven.get("filename") else ""
                        )
                        upload_status = "recovered" if filename else "failed"
                elif uploader:
                    data["upload_intent"] = {**selected, "page_title": row["page_title"]}
                    conn.execute(
                        "UPDATE image_jobs SET selected_json=?,upload_status='pending' WHERE job_id=?",
                        (_json(data), job_id),
                    )
                    conn.commit()
                    filename, upload_status = _image_upload.upload_or_recover(
                        uploader, file_lookup, selected, filename
                    )
                conn.execute(
                    "UPDATE image_jobs SET wiki_filename=?,upload_status=? WHERE job_id=?",
                    (filename or "", upload_status, job_id),
                )
                conn.commit()
            proven = (
                _image_upload.proven_file(file_lookup, filename, selected.get("sha256"))
                if selected and filename
                else None
            )
            file_status = "verified" if proven and proven.get("filename") else row["file_status"]
        else:
            file_status = row["file_status"]
        external_required = any(stages[name]["queries"] for name in _image_views.STAGES[1:]) or any(
            source.get("kind") == "official_page" for source in sources if isinstance(source, dict)
        )
        complete = _search_complete(stages, external_required=external_required)
        reason = _failure_for(
            row["match_status"],
            row["rights_status"],
            file_status,
            upload_status,
            complete,
            selected,
            stages,
        )
        conn.execute(
            """UPDATE image_jobs SET stages_json=?, search_complete=?, upload_status=?, file_status=?,
               wiki_filename=?, failure_reason=?, attempts=attempts+?, next_retry_at=?, updated_at=?
               WHERE job_id=?""",
            (
                _json(stages),
                int(complete),
                upload_status,
                file_status,
                filename,
                reason,
                0,
                retry_schedule(reason, row["attempts"], _now()),
                _now(),
                job_id,
            ),
        )
    return {
        **_image_views.public_job(job_id),
        "operation_requests": settings.PHOTO_ACQUIRE_MAX_REQUESTS - budget.left,
    }
