"""Representative-image acquisition, separate from publication success.

Events are immutable. ``photo_backfill`` remains the outcome projection. ``image_jobs``
is the current account/wiki/document task, including locks and retry checkpoints.
Caller-supplied verified/complete flags are ignored.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from contextvars import ContextVar
from threading import Event, Thread

import mwparserfromhell
from bs4 import BeautifulSoup

from app.core.config import settings
from app.plugin import identity_aliases
from app.plugin.image_sources import extract_image_candidates
from app.storage.pipeline import connect, read_connection

PHOTO_PARAMS = ("사진", "대표사진", "대표 사진", "image", "photo", "썸네일")
JUDGMENTS = ("verified", "needs_review", "rejected")
FAILURES = (
    "search_not_performed",
    "no_candidate_found",
    "rights_unverified",
    "model_mismatch",
    "upload_failed",
    "source_unavailable",
)
STAGES = ("wiki_file", "official_page", "official_media", "commons_external")
HOLD_FAILURES = frozenset({"rights_unverified", "model_mismatch"})
_COLOR_WORDS = ("블랙", "화이트", "실버", "레드", "블루", "black", "white", "silver", "red", "blue")
_MODEL_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-+][A-Za-z0-9]+)+")

_JOBS = """CREATE TABLE IF NOT EXISTS image_jobs (
    job_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    wiki_id TEXT NOT NULL,
    owner TEXT NOT NULL,
    target_key TEXT NOT NULL,
    product_id TEXT NOT NULL DEFAULT '',
    page_title TEXT NOT NULL DEFAULT '',
    page_id INTEGER,
    base_revision_id INTEGER,
    result_revision_id INTEGER,
    stages_json TEXT NOT NULL,
    match_status TEXT NOT NULL,
    rights_status TEXT NOT NULL,
    file_status TEXT NOT NULL,
    upload_status TEXT NOT NULL,
    reflect_status TEXT NOT NULL,
    selected_json TEXT NOT NULL,
    wiki_filename TEXT NOT NULL DEFAULT '',
    failure_reason TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at REAL,
    lock_json TEXT NOT NULL DEFAULT '{}',
    search_complete INTEGER NOT NULL DEFAULT 0,
    migration_review INTEGER NOT NULL DEFAULT 0,
    merged_into TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (account_id, wiki_id, owner, target_key)
)"""
_EVENTS = """CREATE TABLE IF NOT EXISTS image_events (
    event_id TEXT PRIMARY KEY,
    source_ref TEXT NOT NULL UNIQUE,
    job_id TEXT,
    owner TEXT NOT NULL,
    account_id TEXT NOT NULL DEFAULT '',
    wiki_id TEXT NOT NULL DEFAULT '',
    product_id TEXT NOT NULL DEFAULT '',
    page_title TEXT NOT NULL DEFAULT '',
    page_id INTEGER,
    base_revision_id INTEGER,
    result_revision_id INTEGER,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at REAL NOT NULL
)"""
_REVIEW = """CREATE TABLE IF NOT EXISTS photo_identity_review (
    owner TEXT NOT NULL,
    product_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (owner, product_id, snapshot_id)
)"""
_CHECKPOINTS = """CREATE TABLE IF NOT EXISTS photo_apply_checkpoints (
    manifest_hash TEXT NOT NULL,
    target_key TEXT NOT NULL,
    state TEXT NOT NULL,
    result_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (manifest_hash, target_key)
)"""
_LEASES = """CREATE TABLE IF NOT EXISTS photo_apply_leases (
    scope TEXT PRIMARY KEY, token TEXT NOT NULL, expires_at REAL NOT NULL
)"""
_APPLY_LEASE_SEC = 300
_APPLY_LEASE = ContextVar("photo_apply_lease", default=None)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _now():
    return time.time()


def _loads(value, fallback):
    try:
        loaded = json.loads(value or "")
    except (TypeError, json.JSONDecodeError):
        return fallback
    return loaded if isinstance(loaded, type(fallback)) else fallback


def empty_stages():
    return {name: {"performed": False, "limited": False, "queries": []} for name in STAGES}


def target_key(*, page_id=None, title="", product_id=""):
    if type(page_id) is int and page_id > 0:
        return f"page:{page_id}"
    if title and title.strip():
        return "title:" + title.replace("_", " ").strip().casefold()
    if product_id:
        return "product:" + product_id
    raise ValueError("image_target_required")


def job_id_for(account_id, wiki_id, owner, key):
    return "imgjob_" + _digest([account_id, wiki_id, owner, key])[:32]


def ensure(conn):
    """Create photo tables. Reading the queue must not migrate stored rows."""
    for statement in (_JOBS, _EVENTS, _REVIEW, _CHECKPOINTS, _LEASES):
        conn.execute(statement)


def _insert_job(
    conn, *, account_id, wiki_id, owner, key, product_id, title, page_id, review, created_at
):
    jid = job_id_for(account_id, wiki_id, owner, key)
    conn.execute(
        """INSERT OR IGNORE INTO image_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            jid,
            account_id,
            wiki_id,
            owner,
            key,
            product_id or "",
            title or "",
            page_id,
            None,
            None,
            _json(empty_stages()),
            "needs_review",
            "needs_review",
            "",
            "",
            "",
            _json({"candidates": []}),
            "",
            "search_not_performed",
            0,
            None,
            "{}",
            0,
            review,
            None,
            created_at,
            created_at,
        ),
    )
    return jid


def _job(conn, job_id):
    row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        raise ValueError("image_job_not_found")
    return row


def require_image_job(job_id, owner, account_id, wiki_id, product_id="", page_title=""):
    """The authenticated account, wiki, product and page must match the stored job."""
    if not account_id or not wiki_id:
        raise ValueError("image_job_not_owned")
    with connect() as conn:
        ensure(conn)
        row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
        product_matches = bool(
            row and identity_aliases.same_product(conn, owner, row["product_id"], product_id)
        )
    if (
        not row
        or row["owner"] != owner
        or row["account_id"] != account_id
        or row["wiki_id"] != wiki_id
    ):
        raise ValueError("image_job_not_owned")
    if product_id and not product_matches:
        raise ValueError("image_job_not_owned")
    if (
        page_title
        and row["page_title"]
        and page_title.replace("_", " ").strip() != row["page_title"].replace("_", " ").strip()
    ):
        raise ValueError("image_job_not_owned")
    return row


def job_identity(job_id, owner, account_id="", wiki_id="", product_id=""):
    """Server-stored product identity for a job owned by this account and wiki."""
    row = require_image_job(job_id, owner, account_id, wiki_id, product_id)
    selected = _loads(row["selected_json"], {})
    identity = selected.get("identity") if isinstance(selected.get("identity"), dict) else {}
    return identity or identity_from({}, row["page_title"])


def assessment(job, *, approved=False):
    """Each question answered apart; passing one never implies another."""
    selected = job.get("selected") or {}
    validation = selected.get("file_validation") or {}
    return {
        "file_exists": job.get("file_status") in {"verified", "ready"},
        "model_match": job.get("match_status"),
        "quality": validation.get("status") or "not_evaluated",
        "license": {
            "status": job.get("rights_status"),
            "holder": selected.get("rights_holder") or "",
            "name": selected.get("license_name") or "",
        },
        "upload_permission": "approved" if approved else "not_granted",
        "attribution": selected.get("attribution_text") or "",
    }


def public_job(job_id):
    from app.plugin.image_authority import current_review
    from app.plugin.image_job_runtime import run_history, state_view
    from app.plugin.principal import DraftPrincipal

    with connect() as conn:
        ensure(conn)
        job = _public(_job(conn, job_id))
    principal = DraftPrincipal(job["owner"], job["wiki_id"], 0, job["account_id"])
    approved = bool(current_review(principal, job.get("selected") or {}))
    history = run_history(principal, job_id)
    return {
        **job,
        "processing_status": state_view(job, approved=approved),
        "administrator_approved": approved,
        "assessment": assessment(job, approved=approved),
        "last_run_at": history[-1]["started_at"] if history else None,
        "last_failure_reason": history[-1]["error_code"]
        if history and history[-1]["error_code"]
        else job["last_failure_reason"],
    }


def _search_progress(stages, complete):
    """Distinguish a never-started search from incomplete exploration."""
    if complete:
        return "complete"
    if any(
        isinstance(stage, dict)
        and (stage.get("performed") or stage.get("limited") or stage.get("queries"))
        for stage in stages.values()
    ):
        return "partial"
    return "not_started"


def _latest_queries(stage):
    """The newest attempt per requested URL; an older failure stops counting once retried."""
    latest = {}
    for query in stage.get("queries") or []:
        if isinstance(query, dict) and query.get("url"):
            latest[query.get("source_url") or query["url"]] = query
    return latest


def _query_failure(query):
    """Reason a query did not finish, or "". 404 and 410 are final answers, not failures."""
    status = query.get("status") or 0
    if query.get("result"):
        return query["result"]
    return f"http_{status}" if status == 429 or status >= 500 else ""


def _stage_done(stage):
    if not stage.get("performed") or stage.get("limited"):
        return False
    return not any(_query_failure(query) for query in _latest_queries(stage).values())


def _stage_failures(stage):
    return [
        {"url": url, "reason": reason}
        for url, query in _latest_queries(stage).items()
        if (reason := _query_failure(query))
    ]


def _refresh_limited(stage):
    """Recompute from recorded URLs, so a later full pass clears an earlier budget stop."""
    stage["limited"] = any(
        query.get("result") == "budget_limited"
        or (query.get("candidate_count") or 0) > (query.get("validated_count") or 0)
        for query in _latest_queries(stage).values()
    )


def _search_view(stages, complete):
    stages = stages if isinstance(stages, dict) else {}
    pending = []
    urls = []
    limited = False
    failures = {}
    for name in STAGES:
        stage = stages.get(name) if isinstance(stages.get(name), dict) else {}
        if stage.get("limited"):
            limited = True
        if not _stage_done(stage):
            pending.append(name)
        if failed := _stage_failures(stage):
            failures[name] = failed
        for query in stage.get("queries") or []:
            if isinstance(query, dict) and query.get("url"):
                urls.append(str(query["url"]))
    return {
        "complete": bool(complete),
        "progress": _search_progress(stages, bool(complete)),
        "stages": stages,
        "pending_stages": pending,
        "stage_failures": failures,
        "executed_urls": urls,
        "limited": limited,
    }


def _public(row):
    selected = _loads(row["selected_json"], {})
    lock = _loads(row["lock_json"], {})
    stages = _loads(row["stages_json"], {})
    # The stored default stays until a later step rewrites it, even after a search ran.
    reason = (
        ""
        if row["failure_reason"] == "search_not_performed"
        and _search_progress(stages, row["search_complete"]) != "not_started"
        else row["failure_reason"]
    )
    return {
        "job_id": row["job_id"],
        "account_id": row["account_id"],
        "wiki_id": row["wiki_id"],
        "owner": row["owner"],
        "product_id": row["product_id"],
        "page_title": row["page_title"],
        "page_id": row["page_id"],
        "target_key": row["target_key"],
        "base_revision_id": row["base_revision_id"],
        "result_revision_id": row["result_revision_id"],
        "search": _search_view(stages, row["search_complete"]),
        "candidates": list(selected.get("candidates") or []),
        "selected": selected.get("selected"),
        "wiki_filename": row["wiki_filename"],
        "match_status": row["match_status"],
        "rights_status": row["rights_status"],
        "file_status": row["file_status"],
        "upload_status": row["upload_status"],
        "upload_recovery_required": bool(
            selected.get("upload_intent") and row["upload_status"] == "failed"
        ),
        "reflect_status": row["reflect_status"],
        "failure_reason": reason,
        "last_failure_reason": reason,
        "attempts": row["attempts"],
        "next_retry_at": row["next_retry_at"],
        "locked": bool(lock.get("until") and lock["until"] > _now()),
        "migration_review": bool(row["migration_review"]),
        "merged_into": row["merged_into"],
        "evidence_digest": _selection_digest(row),
    }


def _selection_digest(row):
    selected = _loads(row["selected_json"], {}).get("selected") or {}
    return _digest(
        {
            "filename": row["wiki_filename"],
            "match_status": row["match_status"],
            "rights_status": row["rights_status"],
            "sha256": selected.get("sha256") or "",
            "evidence": selected.get("evidence") or "",
        }
    )


def selection_for_hash(job_id):
    """Read the server selection. An empty selection is stable and stores nothing."""
    if not job_id:
        return {"filename": "", "evidence_digest": ""}
    with connect() as conn:
        ensure(conn)
        row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row or row["match_status"] != "verified" or row["rights_status"] != "verified":
        return {"filename": "", "evidence_digest": _selection_digest(row) if row else ""}
    if not row["wiki_filename"] or row["file_status"] not in {"verified", "ready"}:
        return {"filename": "", "evidence_digest": _selection_digest(row)}
    return {"filename": row["wiki_filename"], "evidence_digest": _selection_digest(row)}


def append_event(
    conn,
    *,
    source_ref,
    kind,
    owner,
    payload,
    job_id="",
    account_id="",
    wiki_id="",
    product_id="",
    title="",
    page_id=None,
    base_revision_id=None,
    result_revision_id=None,
):
    event_id = "imgevt_" + _digest([source_ref, kind])[:32]
    conn.execute(
        "INSERT OR IGNORE INTO image_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            event_id,
            source_ref,
            job_id or None,
            owner,
            account_id,
            wiki_id,
            product_id,
            title,
            page_id,
            base_revision_id,
            result_revision_id,
            kind,
            _json(payload),
            _now(),
        ),
    )
    row = conn.execute(
        "SELECT event_id FROM image_events WHERE source_ref=?", (source_ref,)
    ).fetchone()
    if not row:
        raise RuntimeError("image_event_not_durable")
    return row[0]


def record_outcome_event(conn, owner, product_id, outcome_id, photo, result):
    ensure(conn)
    append_event(
        conn,
        source_ref=f"outcome:{outcome_id}",
        kind="dataset_outcome",
        owner=owner,
        product_id=product_id,
        payload={"photo": photo, "publication_verified": result.get("publication_verified")},
        result_revision_id=result.get("revision_id") or result.get("published_revision_id"),
    )


def identity_from(product, title=""):
    """Server-side product identity. Manufacturer is not an image rights holder."""
    product = product or {}
    if not isinstance(product, dict):
        product = {}
    number = str(product.get("model_number") or product.get("sku") or "")
    return {
        "category": str(product.get("category") or ""),
        "manufacturer": str(product.get("manufacturer") or ""),
        "model": str(product.get("model") or ""),
        "model_number": number,
        "sku": str(product.get("sku") or number),
        "hardware_revision": str(product.get("hardware_revision") or ""),
        "variant": str(product.get("variant") or ""),
        "color": str(product.get("color") or ""),
        "output": str(product.get("output") or product.get("watt") or ""),
        "series": str(product.get("series") or ""),
        "generation": str(product.get("generation") or ""),
        "title": title or "",
    }


def _clean_observed(observed):
    """Drop caller verdicts. Only fetched structure can be judged."""
    observed = dict(observed or {})
    for key in ("verified", "match_status", "rights_status", "complete", "file_status"):
        observed.pop(key, None)
    return observed


def _compact(value):
    return re.sub(r"[^a-z0-9]+", "", (value or "").casefold())


def _watts(text):
    return set(re.findall(r"(\d+)\s*w\b", text or "", re.I))


def _tiers(text):
    return {
        tier
        for tier in ("titanium", "platinum", "gold", "silver", "bronze")
        if re.search(rf"\b{tier}\b", text or "", re.I)
    }


def _generations(text):
    return {item.casefold() for item in re.findall(r"atx\s*3\.\d", text or "", re.I)}


def _identity_text(identity):
    return " ".join(
        str(identity.get(key) or "")
        for key in (
            "manufacturer",
            "model",
            "model_number",
            "hardware_revision",
            "variant",
            "sku",
            "output",
        )
    )


def _power_numbers(text):
    return set(re.findall(r"(?<!\d)(\d{3,4})(?!\d)", text or ""))


def _conflicts(left, right):
    for extractor in (_watts, _tiers, _generations):
        wanted, seen = extractor(left), extractor(right)
        if wanted and seen and wanted != seen:
            return True
    wanted, seen = _power_numbers(left), _power_numbers(right)
    return bool(wanted and seen and wanted.isdisjoint(seen))


def _judge_product_match(identity, observed):
    observed = _clean_observed(observed)
    observed.pop("identity", None)
    caption = str(observed.get("caption") or "")
    structured = observed.get("structured") if isinstance(observed.get("structured"), dict) else {}
    models = [str(item) for item in observed.get("models") or [] if str(item).strip()]
    if structured.get("model_number"):
        models.append(str(structured["model_number"]))
    if structured.get("model"):
        models.append(str(structured["model"]))
    models = list(dict.fromkeys(models))
    revisions = [str(item) for item in observed.get("revisions") or [] if str(item).strip()]
    if structured.get("hardware_revision"):
        revisions.append(str(structured["hardware_revision"]))
    colors = [
        str(item)
        for item in (observed.get("colors") or structured.get("colors") or [])
        if str(item).strip()
    ]
    number = identity.get("model_number") or ""
    wanted_revision = identity.get("hardware_revision") or ""
    name = identity.get("model") or ""
    title = identity.get("title") or ""
    evidence = caption[:240]
    blob = " ".join([caption, *models, *revisions])
    name_only = (
        bool(name)
        and caption.strip() in {name, title}
        and not number
        and not observed.get("direct_product_image")
    )
    if _conflicts(_identity_text(identity), blob):
        return {
            "match_status": "rejected",
            "failure_reason": "model_mismatch",
            "evidence": "출력·등급·세대가 이미지 설명과 다릅니다. " + evidence,
        }
    if name_only or (not models and not revisions and number and number not in caption):
        return {
            "match_status": "needs_review",
            "failure_reason": "",
            "evidence": "이미지 캡션·구조화 데이터에 이 모델의 연결이 없습니다.",
        }
    if len(set(models)) > 1 or len(set(colors)) > 1:
        return {
            "match_status": "needs_review",
            "failure_reason": "",
            "evidence": "여러 모델 또는 색상에 공통으로 연결된 이미지입니다. " + evidence,
        }
    if len(set(colors)) == 1 and not identity.get("color"):
        return {
            "match_status": "needs_review",
            "failure_reason": "",
            "evidence": "특정 색상 이미지이며 제품 색상이 확정되지 않았습니다. " + evidence,
        }
    if number and models and number not in models and _compact(number) not in _compact(blob):
        return {
            "match_status": "rejected",
            "failure_reason": "model_mismatch",
            "evidence": "이미지의 모델 번호가 제품과 다릅니다. " + evidence,
        }
    if wanted_revision and revisions and wanted_revision not in revisions:
        return {
            "match_status": "rejected",
            "failure_reason": "model_mismatch",
            "evidence": "이미지의 리비전이 제품과 다릅니다. " + evidence,
        }
    target = number or name
    linked = bool(target) and _compact(target) and _compact(target) in _compact(blob)
    direct = bool(observed.get("direct_product_image")) and linked
    numbered = bool(number) and (models == [number] or (not models and number in caption))
    if (direct or numbered) and (
        not wanted_revision
        or wanted_revision in revisions
        or wanted_revision in caption
        or not revisions
    ):
        if _watts(blob) and not _watts(_identity_text(identity)) and not number:
            return {
                "match_status": "needs_review",
                "failure_reason": "",
                "evidence": "이미지의 출력 구분이 제품 식별과 연결되지 않았습니다. " + evidence,
            }
        return {"match_status": "verified", "failure_reason": "", "evidence": evidence or target}
    return {
        "match_status": "needs_review",
        "failure_reason": "",
        "evidence": evidence or "이미지별 연결 근거가 부족합니다.",
    }


def judge_product_match(identity, observed):
    from app.plugin.image_evaluation import identity_constraints

    legacy = _judge_product_match(identity, observed)
    constraint = identity_constraints(identity, observed)
    if constraint and constraint[0] == "needs_review" and legacy["match_status"] == "rejected":
        return {**legacy, "reason_code": "model_mismatch", "comparisons": constraint[2]}
    if constraint:
        status, reason, comparisons = constraint
        return {
            "match_status": status,
            "failure_reason": "model_mismatch" if status == "rejected" else "",
            "reason_code": reason,
            "comparisons": comparisons,
            "evidence": str(observed.get("caption") or "")[:240],
        }
    result = legacy
    return {
        **result,
        "reason_code": "exact_model"
        if result["match_status"] == "verified"
        else "identity_unconfirmed",
        "comparisons": [
            {
                "field": "model",
                "expected": identity.get("model_number") or identity.get("model"),
                "observed": observed.get("models") or [],
                "caption": str(observed.get("caption") or "")[:500],
            }
        ],
    }


def judge_rights(observed):
    """Reuse the image-scoped rights checker. A page-wide license link is not enough."""
    from app.plugin.image_rights import evaluate_document

    observed = _clean_observed(observed)
    if observed.get("transient") or observed.get("fetch_error"):
        return {
            "rights_status": "needs_review",
            "failure_reason": "source_unavailable",
            "evidence": "",
        }
    html = observed.get("html") or ""
    source = str(observed.get("source_page_url") or "")
    image = str(observed.get("image_url") or "")
    if not html or not source or not image:
        return {
            "rights_status": "needs_review",
            "failure_reason": "rights_unverified",
            "evidence": "",
        }
    record = {
        "source_page_url": source,
        "image_url": image,
        "rights_holder": str(observed.get("rights_holder") or ""),
        "reuse_basis_type": str(observed.get("reuse_basis_type") or "unknown"),
        "reuse_basis": str(observed.get("reuse_basis") or ""),
        "license_name": str(observed.get("license_name") or ""),
        "license_url": str(observed.get("license_url") or ""),
        "attribution_text": str(observed.get("attribution_text") or ""),
    }
    result = evaluate_document(record, BeautifulSoup(html, "html.parser"), source)
    if result.get("rights_status") != "verified":
        return {
            "rights_status": "needs_review",
            "failure_reason": "rights_unverified",
            "evidence": "",
        }
    return {
        "rights_status": "verified",
        "failure_reason": "",
        "evidence": result.get("rights_evidence") or "",
        "license_name": record["license_name"],
        "license_url": record["license_url"],
    }


def parse_html_observation(html, url, identity):
    """Compatibility view: choose only an image linked to the requested product.

    Acquisition uses the complete candidate list, then validates bytes separately.
    """
    candidates = extract_image_candidates(html, url, identity)
    linked = [
        item
        for item in candidates
        if not item.get("quality_hints")
        and judge_product_match(identity, item)["match_status"] == "verified"
    ]
    if linked:
        return linked[0]
    if (
        len(candidates) == 1
        and judge_product_match(identity, candidates[0])["match_status"] == "rejected"
    ):
        return candidates[0]
    return {
        "html": html or "",
        "source_page_url": url,
        "image_url": "",
        "caption": "",
        "direct_product_image": False,
        "source_kind": "external",
    }


def _prioritize_extracted(candidates, identity):
    # Spend the bounded download budget on product-linked images before UI assets.
    # This order is not a match or rights approval.
    return sorted(
        candidates,
        key=lambda item: (
            bool(item.get("quality_hints")),
            judge_product_match(identity, item)["match_status"] != "verified",
            not bool(item.get("structured")),
        ),
    )


def _validate_observation(observed, image_fetcher):
    """Keep byte failures and quality holds distinct from product/rights judgments."""
    content, check = image_fetcher(observed["image_url"])
    observed["file_validation"] = check.get("file_validation") or {}
    observed["byte_error"] = check.get("error_code") or ""
    for key in ("sha256", "mime", "width", "height"):
        observed[key] = check.get(key)
    if content is None:
        observed["observed_file_status"] = "invalid"
    elif check.get("status") == "validated" and not observed.get("quality_hints"):
        observed["observed_file_status"] = "ready" if check.get("sha256") else ""
    else:
        observed["observed_file_status"] = "quality_review"
    return observed


def photo_value(wikitext):
    code = mwparserfromhell.parse(wikitext or "")
    for template in code.filter_templates(recursive=False):
        for param in template.params:
            if str(param.name).strip() in PHOTO_PARAMS and str(param.value).strip():
                return str(param.value).strip()
    return ""


def non_photo_parts(wikitext):
    code = mwparserfromhell.parse(wikitext or "")
    templates = []
    for template in list(code.filter_templates(recursive=False)):
        params = [
            (str(param.name).strip(), str(param.value))
            for param in template.params
            if str(param.name).strip() not in PHOTO_PARAMS
        ]
        templates.append((str(template.name).strip(), params))
        code.remove(template)
    categories = [
        str(link.title).strip()
        for link in code.filter_wikilinks()
        if str(link.title).split(":", 1)[0].strip().casefold() in {"category", "분류"}
    ]
    return {"templates": templates, "categories": categories, "body": str(code)}


def same_non_photo(left, right):
    return non_photo_parts(left) == non_photo_parts(right)


def apply_photo_field(wikitext, filename, *, replace_missing=False):
    """Add an empty photo, or replace only a filename the caller already proved missing."""
    existing = photo_value(wikitext)
    if existing and not replace_missing:
        return {"wikitext": wikitext, "changed": False, "reason": "existing_photo_kept"}
    if existing and existing.replace("_", " ") == filename.replace("_", " "):
        return {"wikitext": wikitext, "changed": False, "reason": "already_set"}
    code = mwparserfromhell.parse(wikitext or "")
    templates = list(code.filter_templates(recursive=False))
    if not templates:
        raise ValueError("photo_template_missing")
    target = templates[0]
    current = None
    for param in target.params:
        if str(param.name).strip() in PHOTO_PARAMS:
            current = param
            break
    if current is None:
        target.add("사진", filename)
    else:
        current.value = filename
    updated = str(code)
    if not same_non_photo(wikitext, updated):
        raise ValueError("article_body_not_preserved")
    return {"wikitext": updated, "changed": True, "reason": "photo_updated"}


def reflect_empty_photo(wikitext, selection):
    filename = (selection or {}).get("filename") or ""
    if not filename or photo_value(wikitext or ""):
        return wikitext or ""
    try:
        return apply_photo_field(wikitext or "", filename)["wikitext"]
    except ValueError:
        return wikitext or ""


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
    return all(_stage_done(stages[name]) for name in STAGES[1:])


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
    if stages is not None and _search_progress(stages, False) == "partial":
        return ""
    return "search_not_performed"


def _schedule(reason, attempts, now):
    from app.plugin.image_job_runtime import retry_policy

    return retry_policy(reason, attempts, now=now)["next_retry_at"]


def open_for_document(principal, snapshot, product):
    product = product or {}
    if not isinstance(product, dict):
        raise ValueError("invalid_product_identity")
    from app.products.normalize import canonical_product_id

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
    key = target_key(page_id=page_id, title=title)
    account, wiki, owner = principal.account_id, principal.wiki_id, principal.username
    review = 0 if account and wiki and (page_id or title) else 1
    now = _now()
    with connect() as conn:
        ensure(conn)
        if page_id:
            previous = job_id_for(account, wiki, owner, target_key(title=title))
            old = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (previous,)).fetchone()
            jid = _insert_job(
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
            jid = _insert_job(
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
        row = _job(conn, jid)
        product_id = product.get("product_id") or ""
        if (
            product_id
            and row["product_id"]
            and not identity_aliases.same_product(conn, owner, row["product_id"], product_id)
        ):
            raise ValueError("image_product_identity_conflict")
        if product_id and not row["product_id"]:
            conn.execute("UPDATE image_jobs SET product_id=? WHERE job_id=?", (product_id, jid))
            row = _job(conn, jid)
        selected = _loads(row["selected_json"], {"candidates": []})
        selected["identity"] = identity_from(product, title)
        if product.get("manufacturer"):
            selected["identity"]["manufacturer"] = str(product["manufacturer"])
        _reuse_candidates(conn, row, selected)
        conn.execute(
            "UPDATE image_jobs SET selected_json=? WHERE job_id=?",
            (_json(selected), jid),
        )
        append_event(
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
    from app.plugin.image_job_runtime import assert_active_lease

    assert_active_lease()
    match = judge_product_match(identity, observed)
    rights = judge_rights({**observed, "source_kind": stage})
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
    from app.plugin.image_authority import REVIEWED_EVIDENCE, current_review
    from app.plugin.principal import DraftPrincipal

    reviewed = current_review(
        DraftPrincipal(row["owner"], row["wiki_id"], 0, row["account_id"]),
        {**observed, "candidate_id": candidate_id, "product_id": row["product_id"]},
    )
    if reviewed and reviewed["kind"] != "published_license" and match["match_status"] == "verified":
        rights = {
            "rights_status": "verified",
            "failure_reason": "",
            "evidence": REVIEWED_EVIDENCE + reviewed["evidence_id"],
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
    from app.plugin.image_evaluation import evaluate_candidate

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
    candidate["quality_score"] = evaluate_candidate(candidate)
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
            append_event(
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
    file_lookup = file_lookup or default_file_lookup
    budget = budget or Budget(
        settings.PHOTO_PREPARE_MAX_LOOKUPS, settings.PHOTO_PREPARE_TIMEOUT_SEC
    )
    identity = identity_from(product, snapshot.page_title)
    if isinstance(product, dict) and product.get("manufacturer"):
        identity["manufacturer"] = str(product["manufacturer"])
    official = bool(isinstance(product, dict) and product.get("official_source_url"))
    with connect() as conn:
        ensure(conn)
        row = _job(conn, job_id)
        stages = _loads(row["stages_json"], empty_stages())
        filename = photo_value(snapshot.wikitext or "")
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
                _save_judgment(conn, _job(conn, job_id), observed, identity, "wiki_file")
        # No official URL: leave external stages unperformed. A time limit is not completion.
        row = _job(conn, job_id)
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
            if _search_progress(stages, False) == "not_started":
                reason = "search_not_performed"
        conn.execute(
            """UPDATE image_jobs SET stages_json=?, search_complete=?, failure_reason=?,
               next_retry_at=?, updated_at=? WHERE job_id=?""",
            (
                _json(stages),
                int(complete),
                reason,
                _schedule(reason, row["attempts"], _now()),
                _now(),
                job_id,
            ),
        )
    return public_job(job_id)


def default_html_fetcher(url):
    from app.integrations.http import FetchError, build_public_session, fetch

    try:
        with build_public_session() as session:
            result = fetch(url, session=session, max_bytes=2 * 1024 * 1024)
    except FetchError as exc:
        raise ConnectionError(exc.code) from exc
    return {"url": result.url, "status": result.status, "text": result.text}


def default_uploader(session, page_title):
    def authorize(selected):
        from app.plugin.image_authority import validate_use
        from app.plugin.image_job_runtime import assert_active_lease
        from app.plugin.tools import _draft_principal

        assert_active_lease()
        return validate_use(_draft_principal(session), selected)

    def upload(selected):
        import base64

        from app.plugin.images import fetch_external_image
        from app.plugin.photo_flow import upload_and_verify

        if (
            selected.get("rights_status") != "verified"
            or selected.get("match_status") != "verified"
            or not selected.get("sha256")
        ):
            raise ConnectionError("rights_unverified")
        from app.plugin.image_authority import validate_use
        from app.plugin.tools import _draft_principal

        validate_use(_draft_principal(session), selected)
        provenance = {
            "rights_status": "verified",
            "source_page_url": selected.get("source_page_url") or "",
            "image_url": selected.get("image_url") or "",
            "rights_holder": selected.get("rights_holder") or "",
            "reuse_basis": selected.get("reuse_basis") or selected.get("license_name") or "",
            "reuse_basis_type": selected.get("reuse_basis_type") or "",
            "license_name": selected.get("license_name") or "",
            "license_url": selected.get("license_url") or "",
            "attribution_text": selected.get("attribution_text") or "",
            "sha256": selected.get("sha256") or "",
        }
        if any(
            not provenance[key]
            for key in (
                "source_page_url",
                "image_url",
                "rights_holder",
                "reuse_basis",
                "reuse_basis_type",
            )
        ):
            raise ConnectionError("rights_unverified")
        content, check = fetch_external_image(selected.get("image_url") or "")
        if (
            content is None
            or check.get("status") != "validated"
            or not selected.get("sha256")
            or check.get("sha256") != selected["sha256"]
        ):
            raise ConnectionError(check.get("error_code") or "upload_failed")
        name = (selected.get("image_url") or "image").split("?", 1)[0].rsplit("/", 1)[-1]
        authorize(selected)
        result = upload_and_verify(
            {
                "base64": base64.b64encode(content).decode("ascii"),
                "mime": check["mime"],
                "width": check["width"],
                "height": check["height"],
                "filename": name,
            },
            {"source": "external", "rights_status": "verified"},
            page_title=page_title,
            task_id="representative-image",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            provenance=provenance,
        )
        if result.get("status") != "verified" or not result.get("filename"):
            raise ConnectionError(result.get("error_code") or "upload_failed")
        if result.get("provenance_status") not in {None, "written"}:
            raise ConnectionError("provenance_write_failed")
        return {"filename": result["filename"]}

    def provenance(intent, name):
        """Check the file's public record, repairing it only under current authority."""
        from app.integrations.mediawiki.errors import MediaWikiError
        from app.integrations.mediawiki.uploads import (
            ProvenanceConflict,
            _ensure_provenance,
            provenance_wikitext,
        )

        _assert_apply_lease()
        authorize(intent)
        record = provenance_wikitext(
            intent.get("page_title") or page_title, intent, sha256=intent.get("sha256") or ""
        )
        try:
            written = _ensure_provenance(
                name, record, wiki_cookies=session.wiki_cookies, wiki_username=session.username
            )
        except ProvenanceConflict:
            return "review_required"
        except (MediaWikiError, OSError, ValueError):
            return "failed"
        return "written" if written else "failed"

    def recover(intent):
        """Find an interrupted upload by bytes, then repair its provenance without uploading."""
        from app.integrations.mediawiki.api import WikiApi
        from app.integrations.mediawiki.uploads import PROVENANCE_ERRORS
        from app.plugin.images import fetch_external_image

        authorize(intent)
        content, check = fetch_external_image(intent.get("image_url") or "")
        if (
            content is None
            or check.get("status") != "validated"
            or check.get("sha256") != intent.get("sha256")
        ):
            return None
        api = WikiApi(cookies=session.wiki_cookies)
        continuation = {}
        found = False
        for _ in range(10):
            response = api.get(
                action="query",
                list="allimages",
                aisha1=hashlib.sha1(content).hexdigest(),
                aiprop="url|sha1",
                ailimit=50,
                **continuation,
            )
            for image in response.get("query", {}).get("allimages", []):
                found = True
                name = image.get("name") or ""
                proven = _proven_file(default_file_lookup, name, intent.get("sha256"))
                if not proven or proven.get("transient"):
                    continue
                state = provenance(intent, name)
                if state == "written":
                    return {"filename": proven["filename"]}
                return {"error_code": PROVENANCE_ERRORS[state]}
            continuation = response.get("continue") or {}
            if not continuation:
                # Only a finished search with no match proves the write never landed.
                return None if found else {"absent": True}
        return None

    upload.recover = recover
    upload.authorize = authorize
    upload.provenance = provenance
    return upload


def default_file_lookup(filename):
    from app.integrations.mediawiki.fileinfo import verify_wiki_file
    from app.plugin.images import fetch_external_image

    checked = verify_wiki_file(filename)
    if checked.get("status") == "verified":
        url = checked.get("url") or ""
        sha = ""
        if url:
            content, image = fetch_external_image(url)
            if content is not None:
                sha = image.get("sha256") or ""
        return {
            "observed_file_status": "verified",
            "filename": checked.get("filename") or filename,
            "url": url,
            "sha256": sha,
            "transient": False,
            "page_text": "",
            "links": [],
        }
    message = checked.get("message") or ""
    if "파일 판이 없습니다" in message:
        return {"observed_file_status": "missing", "filename": filename, "transient": False}
    return {"observed_file_status": "unavailable", "filename": filename, "transient": True}


def _upload_or_recover(uploader, file_lookup, selected, filename):
    fallback = filename or (selected.get("image_url") or "").split("?", 1)[0].rsplit("/", 1)[-1]
    try:
        uploaded = uploader(selected)
    except PermissionError:
        raise
    except (OSError, TimeoutError, ConnectionError):
        recover = getattr(uploader, "recover", None)
        recovered = recover(selected) if recover else None
        name = (recovered or {}).get("filename") or fallback
        proven = _proven_file(file_lookup, name, selected.get("sha256"))
        if proven and proven.get("filename"):
            return proven["filename"], "recovered"
        return filename, "failed"
    name = (uploaded or {}).get("filename") or filename
    return name, "uploaded" if name else "failed"


def _commit_progress(conn, job_id, stages):
    """Commit the candidates and the progress that produced them, then free the write lock."""
    from app.plugin.image_job_runtime import assert_active_lease

    conn.execute(
        "UPDATE image_jobs SET stages_json=?, updated_at=? WHERE job_id=?",
        (_json(stages), _now(), job_id),
    )
    # Holding the write lock here, a stale worker cannot commit past a newer lease.
    assert_active_lease()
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


def _image_bytes(url):
    from app.plugin.images import fetch_external_image

    return fetch_external_image(url)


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
    from app.plugin.image_job_runtime import ACTIVE_LEASE, begin, finish

    run_id, token = begin(job_id)
    context_token = ACTIVE_LEASE.set((job_id, token))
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
        finish(job_id, run_id, token, error=getattr(exc, "code", type(exc).__name__))
        raise
    finally:
        ACTIVE_LEASE.reset(context_token)
    finish(job_id, run_id, token, result)
    return {**public_job(job_id), "operation_requests": result.get("operation_requests", 0)}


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
    file_lookup = file_lookup or default_file_lookup
    image_fetcher = image_fetcher or _image_bytes
    sources = sources or []
    with connect() as conn:
        ensure(conn)
        row = _job(conn, job_id)
        stages = _loads(row["stages_json"], empty_stages())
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

        def cached_fetch(url):
            if url not in image_cache:
                image_cache[url] = raw_image_fetcher(url)
            return image_cache[url]

        image_fetcher = cached_fetch
        for source in sources:
            if not isinstance(source, dict) or not str(source.get("url") or "").strip():
                continue
            kind = source.get("kind") if source.get("kind") in STAGES else "commons_external"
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
                extract_image_candidates(
                    fetched.get("text") or "", fetched.get("url") or source["url"], identity
                )
                if fetched.get("status") in (None, 200)
                else []
            )
            observations = _prioritize_extracted(observations, identity)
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
                _validate_observation(observed, image_fetcher)
                downloaded += 1
                _save_judgment(conn, _job(conn, job_id), observed, identity, kind)
                query["validated_count"] += 1
                _commit_progress(conn, job_id, stages)
            stages[kind]["performed"] = True
            query["finished"] = True
            _refresh_limited(stages[kind])
            append_event(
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
        row = _job(conn, job_id)
        selected = _loads(row["selected_json"], {}).get("selected")
        upload_status = row["upload_status"]
        filename = row["wiki_filename"]
        if upload:
            from app.plugin.image_job_runtime import assert_active_lease

            assert_active_lease()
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
                    _proven_file(file_lookup, filename, selected.get("sha256"))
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
                        proven = _proven_file(file_lookup, recovered_name, selected.get("sha256"))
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
                    filename, upload_status = _upload_or_recover(
                        uploader, file_lookup, selected, filename
                    )
                conn.execute(
                    "UPDATE image_jobs SET wiki_filename=?,upload_status=? WHERE job_id=?",
                    (filename or "", upload_status, job_id),
                )
                conn.commit()
            proven = (
                _proven_file(file_lookup, filename, selected.get("sha256"))
                if selected and filename
                else None
            )
            file_status = "verified" if proven and proven.get("filename") else row["file_status"]
        else:
            file_status = row["file_status"]
        external_required = any(stages[name]["queries"] for name in STAGES[1:]) or any(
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
                _schedule(reason, row["attempts"], _now()),
                _now(),
                job_id,
            ),
        )
    return {
        **public_job(job_id),
        "operation_requests": settings.PHOTO_ACQUIRE_MAX_REQUESTS - budget.left,
    }


def record_intent(principal, prepared, submission_id, candidate):
    """Persist the image intent before a wiki write. Failure must abort the write."""
    job_id = prepared.get("image_job_id") or ""
    with connect() as conn:
        ensure(conn)
        image = {"filename": "", "evidence_digest": ""}
        if job_id:
            row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
            if row and row["match_status"] == "verified" and row["rights_status"] == "verified":
                image = {
                    "filename": row["wiki_filename"],
                    "evidence_digest": _selection_digest(row),
                }
            elif row:
                image = {"filename": "", "evidence_digest": _selection_digest(row)}
        append_event(
            conn,
            source_ref=f"intent:{submission_id}",
            kind="write_intent",
            owner=principal.username,
            job_id=job_id,
            account_id=principal.account_id,
            wiki_id=principal.wiki_id,
            product_id=str((prepared.get("product") or {}).get("product_id") or ""),
            title=prepared.get("page_title") or "",
            base_revision_id=prepared.get("base_revision_id"),
            payload={
                "candidate_hash": candidate.get("candidate_hash"),
                "content_hash": candidate.get("content_hash"),
                "image": image,
            },
        )


def record_published_result(principal, prepared, snapshot, candidate):
    job_id = prepared.get("image_job_id") or ""
    reflected = photo_value(snapshot.wikitext or "")
    with connect() as conn:
        ensure(conn)
        if job_id:
            row = _job(conn, job_id)
            verified = (
                row["match_status"] == "verified"
                and row["rights_status"] == "verified"
                and reflected.replace("_", " ") == (row["wiki_filename"] or "").replace("_", " ")
                and reflected
            )
            conn.execute(
                """UPDATE image_jobs SET page_id=?, result_revision_id=?, reflect_status=?, updated_at=?
                   WHERE job_id=?""",
                (
                    snapshot.page_id,
                    snapshot.revision_id,
                    "verified" if verified else "absent",
                    _now(),
                    job_id,
                ),
            )
            row = _job(conn, job_id)
            reason = "" if verified else (row["failure_reason"] or "")
            if not verified and not reason:
                if (
                    _search_progress(_loads(row["stages_json"], {}), bool(row["search_complete"]))
                    == "not_started"
                ):
                    reason = "search_not_performed"
        else:
            reason = "search_not_performed"
            verified = False
        append_event(
            conn,
            source_ref=f"published:{prepared['preparation_id']}:{snapshot.revision_id}",
            kind="published",
            owner=principal.username,
            job_id=job_id,
            account_id=principal.account_id,
            wiki_id=principal.wiki_id,
            title=snapshot.page_title,
            page_id=snapshot.page_id,
            result_revision_id=snapshot.revision_id,
            payload={"reflected": bool(verified), "filename": reflected},
        )
    product = prepared.get("product") if isinstance(prepared.get("product"), dict) else {}
    product_id = str(
        product.get("product_id") or f"document:{principal.wiki_id}:{snapshot.page_id}"
    )
    from app.collection import dataset

    saved = dataset.capture(
        principal.username,
        product_id,
        {
            "product_id": product_id,
            "model": product.get("model"),
            "category": product.get("category"),
        },
        snapshot.wikitext or "",
        {"mode": prepared.get("publication_intent"), "preparation_id": prepared["preparation_id"]},
    )
    try:
        dataset.finish(
            principal.username,
            saved["snapshot_id"],
            {
                "published": True,
                "revision_id": snapshot.revision_id,
                "page_id": snapshot.page_id,
                "preparation_id": prepared["preparation_id"],
            },
            photo={
                "included": verified,
                "verified": verified,
                "filename": reflected,
                "reason": reason,
                "checked_revision_id": snapshot.revision_id,
                "absence_verified": not reflected,
            },
        )
    except Exception:
        with connect() as conn:
            ensure(conn)
            append_event(
                conn,
                source_ref=f"tracking:{prepared['preparation_id']}:{snapshot.revision_id}",
                kind="tracking_failed",
                owner=principal.username,
                job_id=job_id,
                account_id=principal.account_id,
                wiki_id=principal.wiki_id,
                title=snapshot.page_title,
                page_id=snapshot.page_id,
                result_revision_id=snapshot.revision_id,
                payload={"published": True, "recoverable": True},
            )
        raise


def note_direct(owner, title, filename, reports, *, account_id="", wiki_id=""):
    review = 0 if account_id and wiki_id else 1
    with connect() as conn:
        ensure(conn)
        jid = _insert_job(
            conn,
            account_id=account_id,
            wiki_id=wiki_id,
            owner=owner,
            key=target_key(title=title),
            product_id="",
            title=title,
            page_id=None,
            review=review,
            created_at=_now(),
        )
        append_event(
            conn,
            source_ref=f"direct:{jid}:{_digest(filename or title)[:12]}",
            kind="direct_intent",
            owner=owner,
            job_id=jid,
            account_id=account_id,
            wiki_id=wiki_id,
            title=title,
            payload={
                "filename": filename or "",
                "search_complete": False,
                "failure_reason": "search_not_performed" if not filename else "",
                "images": [
                    {
                        key: value
                        for key, value in report.items()
                        if key in {"source", "status", "error_code", "filename"}
                    }
                    for report in reports
                    if isinstance(report, dict)
                ],
            },
        )


def locked_product_ids(conn, owner):
    now = _now()
    found = set()
    for row in conn.execute("SELECT product_id, lock_json FROM image_jobs WHERE owner=?", (owner,)):
        lock = _loads(row["lock_json"], {})
        if lock.get("until") and lock["until"] > now and row["product_id"]:
            found.add(row["product_id"])
    return found


def overlay(owner, rows):
    keys = (
        "search",
        "candidates",
        "failure_reason",
        "match_status",
        "rights_status",
        "attempts",
        "next_retry_at",
        "locked",
        "wiki_filename",
        "file_status",
        "upload_status",
        "reflect_status",
    )
    with read_connection() as conn:
        jobs = (
            conn.execute("SELECT * FROM image_jobs WHERE owner=?", (owner,)).fetchall()
            if conn is not None and "image_jobs" in _table_names(conn)
            else []
        )
    by_product = {row["product_id"]: row for row in jobs if row["product_id"]}
    enriched = []
    for row in rows:
        if job := by_product.get(row["product_id"]):
            extra = _public(job)
        else:
            extra = {
                "search": _search_view(empty_stages(), False),
                "candidates": [],
                "failure_reason": row.get("reason") or "search_not_performed",
                "match_status": "needs_review",
                "rights_status": "needs_review",
                "attempts": 0,
                "next_retry_at": None,
                "locked": False,
                "wiki_filename": "",
                "file_status": "",
                "upload_status": "",
                "reflect_status": "",
            }
        enriched.append({**row, **{key: extra.get(key) for key in keys}})
    return enriched


def _candidate_disposition(row, jobs, account_id, wiki_id):
    """Decide whether a stored candidate may be attached. Never promotes rights."""
    data = dict(row)
    bound_account = str(data.get("account_id") or "")
    bound_wiki = str(data.get("wiki_id") or "")
    if not bound_account or not bound_wiki:
        return "migration_review", None
    if bound_account != account_id or bound_wiki != wiki_id:
        return "rejected", None
    matches = [
        job for job in jobs if job["product_id"] and job["product_id"] == data.get("product_id")
    ]
    if len(matches) != 1:
        return ("rejected" if data.get("product_id") else "unresolved"), None
    if (
        data.get("rights_status") != "verified"
        or data.get("match_status") != "verified"
        or not data.get("sha256")
        or not data.get("license_url")
        or data.get("reuse_basis_type") in (None, "", "unknown")
    ):
        return "unresolved", None
    job = matches[0]
    identity = _loads(job["selected_json"], {}).get("identity") or {}
    evidence = " ".join(
        str(data.get(key) or "") for key in ("match_evidence", "server_match_evidence")
    )
    model = str(identity.get("model_number") or identity.get("model") or "")
    revision = str(identity.get("hardware_revision") or "")
    if model and _compact(model) not in _compact(evidence):
        return "unresolved", None
    if revision and revision.casefold() not in evidence.casefold():
        found = re.search(r"rev(?:ision)?\s*[a-z0-9.]+", evidence, re.I)
        return ("rejected" if found else "unresolved"), None
    if model and _conflicts(f"{model} {revision} {identity.get('output') or ''}", evidence):
        return "rejected", None
    return "linked", job


def _attach_verified_candidate(conn, row, job):
    selected = _loads(job["selected_json"], {"candidates": []})
    candidates = list(selected.get("candidates") or [])
    data = dict(row)
    refreshed = {
        "candidate_id": data.get("candidate_id"),
        "image_url": data.get("image_url") or "",
        "source_page_url": data.get("source_page_url") or "",
        "sha256": data.get("sha256") or "",
        "rights_status": data.get("rights_status") or "needs_review",
        "match_status": data.get("match_status") or "needs_review",
        "rights_holder": data.get("rights_holder") or "",
        "reuse_basis": data.get("reuse_basis") or "",
        "reuse_basis_type": data.get("reuse_basis_type") or "",
        "license_name": data.get("license_name") or "",
        "license_url": data.get("license_url") or "",
        "attribution_text": data.get("attribution_text") or "",
        "wiki_scoped": True,
        "migration_review": False,
        "reused": True,
        "account_id": data.get("account_id"),
        "wiki_id": data.get("wiki_id"),
    }
    retained = []
    replaced = False
    for item in candidates:
        if isinstance(item, dict) and (
            item.get("candidate_id") == data.get("candidate_id")
            or item.get("sha256") == data.get("sha256")
        ):
            if not replaced:
                retained.append(refreshed)
                replaced = True
        else:
            retained.append(item)
    if not replaced:
        retained.append(refreshed)
    if retained == candidates:
        return
    candidates = retained
    selected["candidates"] = candidates
    encoded = _json(selected)
    conn.execute(
        "UPDATE image_jobs SET selected_json=?, updated_at=? WHERE job_id=?",
        (encoded, _now(), job["job_id"]),
    )
    return encoded


def review_legacy_image_candidates(owner, account_id, wiki_id, *, dry_run=False):
    """Classify stored candidates without deleting them or assigning a wiki."""
    if not owner or not account_id or not wiki_id:
        raise ValueError("image_queue_scope_required")
    counts = {"linked": 0, "migration_review": 0, "rejected": 0, "unresolved": 0}
    with read_connection() if dry_run else connect() as conn:
        if conn is None:
            return {**counts, "total": 0}
        if not dry_run:
            ensure(conn)
        tables = {
            item[0] for item in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "image_candidates" not in tables:
            return {**counts, "total": 0}
        jobs = (
            [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM image_jobs WHERE owner=? AND account_id=? AND wiki_id=?",
                    (owner, account_id, wiki_id),
                )
            ]
            if "image_jobs" in tables
            else []
        )
        rows = conn.execute(
            "SELECT * FROM image_candidates WHERE owner=?",
            (owner,),
        ).fetchall()
        for row in rows:
            outcome, job = _candidate_disposition(row, jobs, account_id, wiki_id)
            if outcome == "linked" and job is not None and not dry_run:
                updated = _attach_verified_candidate(conn, row, job)
                if updated:
                    job["selected_json"] = updated
            counts[outcome] += 1
    return {**counts, "total": sum(counts.values())}


def unwritten_document_jobs(conn, tables):
    """Jobs from a Web preparation that never published: no article exists to need a photo."""
    if not {"document_preparations", "document_submissions"} <= tables:
        return set()
    return {
        row[0]
        for row in conn.execute(
            """SELECT json_extract(p.payload_json,'$.image_job_id') FROM document_preparations p
               WHERE NOT EXISTS (SELECT 1 FROM document_submissions s
                   WHERE s.preparation_id=p.preparation_id AND s.state='published')"""
        )
        if row[0]
    }


def _table_names(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _legacy_matches_job(row, detail, job):
    checked = detail.get("checked_revision_id")
    completed = job["result_revision_id"]
    if (
        job["reflect_status"] == "verified"
        and detail.get("absence_verified") is True
        and type(checked) is int
        and type(completed) is int
        and checked > completed
    ):
        return False
    if detail.get("page_id") and job["page_id"]:
        return detail["page_id"] == job["page_id"]
    if detail.get("page_title") and job["page_title"]:
        return (
            detail["page_title"].replace("_", " ").strip().casefold()
            == job["page_title"].replace("_", " ").strip().casefold()
        )
    return bool(row["product_id"] and row["product_id"] == job["product_id"])


def list_missing_photo_tasks(owner, account_id, wiki_id, *, limit=20, offset=0):
    """Read current wiki image jobs alongside unbound legacy projection entries.

    Pagination is applied AFTER combining both sources. Legacy entries remain
    migration_review and cannot authorize a wiki write or candidate reuse.
    """
    if not account_id or not wiki_id:
        raise ValueError("image_queue_scope_required")
    with read_connection() as conn:
        tables = _table_names(conn) if conn is not None else set()
        scoped_jobs = (
            conn.execute(
                """SELECT * FROM image_jobs
               WHERE owner=? AND account_id=? AND wiki_id=?
                 AND merged_into IS NULL
               ORDER BY updated_at, job_id""",
                (owner, account_id, wiki_id),
            ).fetchall()
            if "image_jobs" in tables
            else []
        )
        unwritten = unwritten_document_jobs(conn, tables)
        jobs = [
            job
            for job in scoped_jobs
            if job["reflect_status"] != "verified"
            and not (job["page_id"] is None and job["job_id"] in unwritten)
        ]
        candidate_columns = (
            {row[1] for row in conn.execute("PRAGMA table_info(image_candidates)")}
            if "image_candidates" in tables
            else set()
        )
        visible_candidates = (
            {
                row["candidate_id"]: row["product_id"]
                for row in conn.execute(
                    "SELECT candidate_id,product_id FROM image_candidates WHERE owner=? AND account_id=? AND wiki_id=?",
                    (owner, account_id, wiki_id),
                )
            }
            if {"account_id", "wiki_id"} <= candidate_columns
            else {}
        )
        legacy = (
            conn.execute(
                """SELECT * FROM photo_backfill
               WHERE owner=? AND status='pending'
               ORDER BY updated_at, product_id""",
                (owner,),
            ).fetchall()
            if "photo_backfill" in tables
            else []
        )

    entries = []
    for job in jobs:
        item = _public(job)

        # Old jobs can retain snapshots of foreign or unbound candidates. Filter at read
        # time as well as ingestion; a stored wiki_scoped flag is not identity evidence.
        def visible(candidate, product_id=job["product_id"], scoped_job_id=job["job_id"]):
            if not isinstance(candidate, dict):
                return False
            if str(candidate.get("candidate_id") or "").startswith("discovered_"):
                expected = (
                    "discovered_"
                    + _digest(
                        [
                            scoped_job_id,
                            candidate.get("source_page_url") or "",
                            candidate.get("image_url") or "",
                        ]
                    )[:24]
                )
                return (
                    candidate["candidate_id"] == expected
                    and candidate.get("product_id") == product_id
                )
            if candidate.get("candidate_id"):
                return (
                    bool(product_id)
                    and visible_candidates.get(candidate["candidate_id"]) == product_id
                )
            return (
                not candidate.get("migration_review") and candidate.get("wiki_scoped") is not False
            )

        item["candidates"] = [candidate for candidate in item["candidates"] if visible(candidate)]
        if item["selected"] and not visible(item["selected"]):
            item["selected"] = None
        entries.append(
            {
                **item,
                "source": "image_jobs",
                "status": "pending",
                "reason": item["failure_reason"] or "representative_photo_unavailable",
                "snapshot_id": None,
                "created_at": job["created_at"],
                "updated_at": job["updated_at"],
                "detail": {},
            }
        )

    for row in legacy:
        detail = _loads(row["detail_json"], {})
        # Never expose a historical row explicitly bound to a different account/wiki.
        if detail.get("account_id") not in (None, "", account_id):
            continue
        if detail.get("wiki_id") not in (None, "", wiki_id):
            continue
        if any(_legacy_matches_job(row, detail, job) for job in scoped_jobs):
            continue
        scoped = (
            detail.get("account_id") == account_id
            and detail.get("wiki_id") == wiki_id
            and (detail.get("page_id") or detail.get("page_title"))
        )
        # Expose only minimal legacy metadata; do not treat this as verified evidence.
        entries.append(
            {
                **dict(row),
                "detail_json": "{}",
                "source": "legacy_photo_backfill",
                "migration_review": not scoped,
                "detail": {},
                "job_id": None,
                "page_title": str(detail.get("page_title") or ""),
                "search": _search_view(empty_stages(), False),
                "candidates": [],
                "failure_reason": row["reason"] or "search_not_performed",
                "match_status": "needs_review",
                "rights_status": "needs_review",
                "attempts": 0,
                "next_retry_at": None,
                "locked": False,
                "wiki_filename": "",
                "file_status": "",
                "upload_status": "",
                "reflect_status": "",
            }
        )
    entries.sort(
        key=lambda item: (
            item["updated_at"],
            item["page_title"] or item["product_id"] or "",
            item.get("job_id") or "",
        )
    )
    counts = {
        "image_jobs": sum(item["source"] == "image_jobs" for item in entries),
        "legacy_photo_backfill": sum(item["source"] == "legacy_photo_backfill" for item in entries),
    }
    return {
        "items": entries[offset : offset + limit],
        "total": len(entries),
        "offset": offset,
        "limit": limit,
        "source_counts": counts,
    }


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
        identity = identity_from(latest.get("product") or {}, latest.get("page_title") or "")
        observed = latest.get("observed") or {}
        match = (
            judge_product_match(identity, observed)
            if observed
            else {
                "match_status": "needs_review",
                "evidence": "",
            }
        )
        rights = (
            judge_rights(observed)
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
                if not hold and not photo_value(latest.get("wikitext") or "")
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
        fetched = default_html_fetcher(url)
    except (OSError, TimeoutError, ConnectionError, ValueError):
        return {"fetch_error": True, "transient": True}
    if fetched.get("status") not in (None, 200):
        return {"fetch_error": True}
    observations = extract_image_candidates(
        fetched.get("text") or "", fetched.get("url") or url, identity
    )
    checked = []
    for observed in _prioritize_extracted(observations, identity)[: settings.PHOTO_MAX_CANDIDATES]:
        _validate_observation(observed, _image_bytes)
        checked.append(observed)
        if (
            observed.get("observed_file_status") == "ready"
            and judge_product_match(identity, observed)["match_status"] == "verified"
            and judge_rights(observed)["rights_status"] == "verified"
        ):
            return observed
    return checked[0] if checked else {}


def _report_key(item):
    try:
        return target_key(page_id=item.get("page_id"), title=item.get("page_title") or "")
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
        raise ValueError("invalid_photo_transition")
    if state == "complete" and not payload.get("filename"):
        raise ValueError("invalid_photo_transition")
    if (
        state in {"running", "complete"}
        and payload.get("reflected")
        and not payload.get("filename")
    ):
        raise ValueError("invalid_photo_transition")
    conn.execute(
        "INSERT OR REPLACE INTO photo_apply_checkpoints VALUES (?,?,?,?,?)",
        (manifest_hash, key, state, _json(payload), _now()),
    )


def _claim_apply(item, manifest_hash, key, expected_prior):
    # The lease is scoped to the document, not the manifest: two batches cannot edit it.
    scope = _digest([item.get("account_id") or "", item.get("wiki_id") or "", key])
    token = secrets.token_hex(24)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ensure(conn)
        prior = _checkpoint(conn, manifest_hash, key)
        if (dict(prior) if prior else None) != (dict(expected_prior) if expected_prior else None):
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
        raise ValueError("photo_apply_lease_lost")


def _assert_apply_lease():
    lease = _APPLY_LEASE.get()
    if lease:
        with connect() as conn:
            _renew_apply(conn, *lease)


def _pulse_apply(lease, stopped):
    while not stopped.wait(min(30, _APPLY_LEASE_SEC / 3)):
        try:
            with connect() as conn:
                _renew_apply(conn, *lease)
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
        ensure(conn)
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
        conn.execute("BEGIN IMMEDIATE")
        ensure(conn)
        lease = _APPLY_LEASE.get()
        if lease:
            _renew_apply(conn, *lease)
            prior = _checkpoint(conn, manifest_hash, key)
            payload = {**(_loads(prior["result_json"], {}) if prior else {}), **payload}
        _save_checkpoint(conn, manifest_hash, key, state, payload)


def _finish(manifest_hash, key, state, payload, **public):
    _remember(
        manifest_hash,
        key,
        state,
        {**payload, "hold_reason": public.get("hold_reason", ""), "stage": state},
    )
    return {"target_key": key, "applied": False, **public}


def _same_filename(left, right):
    return (left or "").replace("_", " ").strip() == (right or "").replace("_", " ").strip()


def _proven_file(file_lookup, filename, sha):
    """A wiki file is the same image only when its bytes hash matches."""
    if not filename or not sha:
        return None
    looked = file_lookup(filename)
    if looked.get("transient"):
        return {"transient": True}
    if (
        looked.get("observed_file_status") == "verified"
        and looked.get("url")
        and looked.get("sha256")
        and looked["sha256"] == sha
    ):
        return {"filename": looked.get("filename") or filename, "sha256": sha}
    return None


def _recover_completed(latest, item, prior, observed, file_lookup, renderer):
    if (
        latest.get("product_id")
        and item.get("product_id")
        and latest["product_id"] != item["product_id"]
    ):
        return None
    current = photo_value(latest.get("wikitext") or "")
    if not current:
        return None
    intended, sha = "", ""
    if prior and prior.get("filename") and prior.get("sha256"):
        intended, sha = prior["filename"], prior["sha256"]
    elif (
        observed.get("filename")
        and observed.get("sha256")
        and _same_filename(observed.get("filename"), current)
    ):
        intended, sha = observed["filename"], observed["sha256"]
    if not intended or not _same_filename(current, intended):
        return None
    proven = _proven_file(file_lookup, current, sha)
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
    from app.integrations.mediawiki.errors import WikiApiError

    return isinstance(exc, WikiApiError) and exc.code in {"editconflict", "pagedeleted"}


def _prior_payload(manifest_hash, key):
    with connect() as conn:
        ensure(conn)
        row = _checkpoint(conn, manifest_hash, key)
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
    key = target_key(page_id=latest.get("page_id"), title=latest.get("page_title") or "")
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
        append_event(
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


def _apply_one(item, *, key, manifest_hash, reader, writer, file_lookup, renderer, uploader):
    from app.integrations.mediawiki.errors import WikiApiError

    stored = _owned_candidates(
        item.get("owner") or "",
        item.get("product_id") or "",
        item.get("account_id") or "",
        item.get("wiki_id") or "",
    )
    evidence = _item_evidence(item, stored)
    prior = _prior_payload(manifest_hash, key)
    latest = reader(item.get("page_id"), item.get("page_title"))
    if latest.get("page_id") and item.get("page_id") and latest["page_id"] != item["page_id"]:
        return _finish(
            manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate"
        )
    if (
        latest.get("product_id")
        and item.get("product_id")
        and latest["product_id"] != item["product_id"]
    ):
        return _finish(
            manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate"
        )
    revision_matches = latest.get("revision_id") == item.get("latest_revision_id") and latest.get(
        "body_hash"
    ) == item.get("body_hash")
    if not revision_matches:
        recovered = _recover_completed(
            latest, item, prior, latest.get("observed") or {}, file_lookup, renderer
        )
        if recovered and recovered.get("transient"):
            return _finish(
                manifest_hash,
                key,
                "retryable",
                {
                    "evidence": evidence,
                    "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                },
                hold_reason="source_unavailable",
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
            return {
                "target_key": key,
                "applied": False,
                "already": True,
                "revision_id": latest.get("revision_id"),
                "filename": recovered["filename"],
                "hold_reason": "",
            }
        return _finish(
            manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate"
        )
    current = photo_value(latest.get("wikitext") or "")
    if current:
        looked = file_lookup(current)
        if looked.get("transient"):
            return _finish(
                manifest_hash,
                key,
                "retryable",
                {"evidence": evidence, "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC},
                hold_reason="source_unavailable",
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
            return {
                "target_key": key,
                "applied": False,
                "already": True,
                "revision_id": latest.get("revision_id"),
                "filename": looked.get("filename") or current,
                "hold_reason": "",
            }
        return _finish(
            manifest_hash,
            key,
            "held",
            {"evidence": evidence},
            hold_reason="existing_photo_preserved",
        )
    identity = identity_from(latest.get("product") or {}, latest.get("page_title") or "")
    observed = dict(latest.get("observed") or {})
    if not observed.get("image_url") and (
        item.get("official_source_url") or item.get("candidate_url")
    ):
        observed = _recheck_source(item, identity) or observed
    scoped = [row for row in stored if row.get("wiki_scoped") and row.get("source_page_url")]
    if not observed.get("sha256") and scoped:
        refreshed = _recheck_source(
            {
                "official_source_url": scoped[0].get("source_page_url") or "",
                "candidate_url": scoped[0].get("image_url") or "",
            },
            identity,
        )
        if refreshed.get("fetch_error"):
            return _finish(
                manifest_hash,
                key,
                "retryable",
                {
                    "evidence": evidence,
                    "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                },
                hold_reason="source_unavailable",
            )
        if refreshed.get("sha256") and refreshed["sha256"] == scoped[0].get("sha256"):
            observed = refreshed
        elif refreshed.get("sha256"):
            return _finish(
                manifest_hash,
                key,
                "held",
                {"evidence": evidence, "candidate_ids": [scoped[0].get("candidate_id")]},
                hold_reason="rights_unverified",
            )
    if stored and not observed.get("sha256"):
        return _finish(
            manifest_hash,
            key,
            "held",
            {"evidence": evidence, "candidate_ids": [row.get("candidate_id") for row in stored]},
            hold_reason="rights_unverified",
        )
    if observed.get("observed_file_status") in {"invalid", "quality_review"}:
        return _finish(
            manifest_hash,
            key,
            "held",
            {"evidence": evidence, "file_validation": observed.get("file_validation") or {}},
            hold_reason="candidate_invalid"
            if observed["observed_file_status"] == "invalid"
            else "quality_review_required",
        )
    match = judge_product_match(identity, observed)
    rights = judge_rights(observed)
    if match["match_status"] != "verified" or rights["rights_status"] != "verified":
        reason = match.get("failure_reason") or rights.get("failure_reason") or "rights_unverified"
        state = "retryable" if reason == "source_unavailable" else "held"
        return _finish(
            manifest_hash,
            key,
            state,
            {"evidence": evidence, "next_retry_at": _schedule(reason, 1, _now())},
            hold_reason=reason,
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
            return _blocked_use(manifest_hash, key, evidence, exc)
    if not candidate["sha256"]:
        return _finish(
            manifest_hash, key, "held", {"evidence": evidence}, hold_reason="no_candidate_found"
        )
    filename = ""
    receipt_name = (prior or {}).get("filename") or ""
    receipt_sha = (prior or {}).get("sha256") or ""
    if receipt_name and receipt_sha == candidate["sha256"]:
        proven = _proven_file(file_lookup, receipt_name, receipt_sha)
        if proven and proven.get("transient"):
            return _finish(
                manifest_hash,
                key,
                "retryable",
                {
                    "evidence": evidence,
                    "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                },
                hold_reason="source_unavailable",
            )
        if proven and proven.get("filename"):
            filename = proven["filename"]
    named = observed.get("filename") or ""
    if not filename and named:
        looked = file_lookup(named)
        if looked.get("transient"):
            return _finish(
                manifest_hash,
                key,
                "retryable",
                {"evidence": evidence, "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC},
                hold_reason="source_unavailable",
            )
        same_hash = bool(looked.get("sha256")) and looked.get("sha256") == candidate["sha256"]
        if looked.get("observed_file_status") == "verified" and same_hash:
            filename = looked.get("filename") or named
    if not filename:
        intent = (prior or {}).get("upload_intent")
        if intent:
            # An interrupted remote write must be reconciled, never blindly repeated.
            recover = getattr(uploader, "recover", None)
            _assert_apply_lease()
            if intent.get("sha256") != candidate["sha256"]:
                return _finish(
                    manifest_hash,
                    key,
                    "held",
                    {"evidence": evidence},
                    hold_reason="upload_candidate_changed",
                )
            try:
                uploaded = recover(intent) if recover else None
            except PermissionError as exc:
                return _blocked_use(manifest_hash, key, evidence, exc)
            except (OSError, TimeoutError, ConnectionError, WikiApiError):
                uploaded = None
            if (uploaded or {}).get("absent"):
                intent = None
            elif not uploaded or not uploaded.get("filename"):
                return _finish(
                    manifest_hash,
                    key,
                    "retryable",
                    {
                        "evidence": evidence,
                        "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                    },
                    hold_reason=(uploaded or {}).get("error_code") or "upload_outcome_unknown",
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
            _assert_apply_lease()
            try:
                uploaded = uploader(candidate)
            except PermissionError as exc:
                return _blocked_use(manifest_hash, key, evidence, exc)
            except (OSError, TimeoutError, ConnectionError):
                return _finish(
                    manifest_hash,
                    key,
                    "retryable",
                    {
                        "evidence": evidence,
                        "next_retry_at": _now() + settings.PHOTO_BACKFILL_RETRY_SEC,
                    },
                    hold_reason="upload_failed",
                )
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
    proven = _proven_file(file_lookup, filename, candidate["sha256"])
    if filename and (not proven or proven.get("transient")):
        return _finish(
            manifest_hash,
            key,
            "retryable" if proven else "held",
            {"evidence": evidence},
            hold_reason="source_unavailable" if proven else "file_hash_mismatch",
        )
    if not filename:
        return _finish(
            manifest_hash, key, "failed", {"evidence": evidence}, hold_reason="upload_failed"
        )
    confirm = getattr(uploader, "provenance", None)
    if confirm:
        try:
            record = confirm({**candidate, "page_title": latest["page_title"]}, filename)
        except PermissionError as exc:
            return _blocked_use(manifest_hash, key, evidence, exc)
        if record != "written":
            from app.integrations.mediawiki.uploads import PROVENANCE_ERRORS

            return _finish(
                manifest_hash,
                key,
                "held",
                {"evidence": evidence, "filename": filename},
                hold_reason=PROVENANCE_ERRORS[record],
            )
    try:
        edited = apply_photo_field(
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
        _assert_apply_lease()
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
        retry_match = judge_product_match(
            identity_from(latest.get("product") or {}, latest.get("page_title") or ""),
            retry_observed,
        )
        retry_rights = judge_rights(retry_observed)
        if retry_match["match_status"] != "verified" or retry_rights["rights_status"] != "verified":
            return _finish(
                manifest_hash, key, "held", {"evidence": evidence}, hold_reason="reinvestigate"
            )
        current = photo_value(latest.get("wikitext") or "")
        if current and not _same_filename(current, filename):
            looked = file_lookup(current)
            if current:
                return _finish(
                    manifest_hash,
                    key,
                    "held",
                    {"evidence": evidence},
                    hold_reason="existing_photo_preserved",
                )
        if photo_value(latest.get("wikitext") or "").replace("_", " ") == filename.replace(
            "_", " "
        ):
            saved = {
                "revision_id": latest.get("revision_id"),
                "wikitext": latest.get("wikitext"),
                "page_title": latest.get("page_title"),
            }
        else:
            try:
                edited = apply_photo_field(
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
            _assert_apply_lease()
            try:
                if authorize:
                    authorize(candidate)
            except PermissionError as exc:
                return _blocked_use(manifest_hash, key, evidence, exc)
            saved = writer(latest["page_title"], edited["wikitext"], latest["revision_id"])
    proven = _proven_file(file_lookup, filename, candidate["sha256"])
    confirmed = (
        filename
        and photo_value(saved.get("wikitext") or "").replace("_", " ") == filename.replace("_", " ")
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
        else identity_from({}, row["page_title"])
    )


def _recheck_observed(candidate, identity):
    from app.plugin.photo_extract import _accept_url

    url = candidate.get("source_page_url") or ""
    unavailable = {"match_status": "unavailable", "reason_code": "source_unavailable"}
    lost = {
        "match_status": "needs_review",
        "reason_code": "image_not_on_source",
        "evidence": "최신 출처에서 이 이미지와 제품의 연결을 찾지 못했습니다.",
    }
    try:
        fetched = default_html_fetcher(url)
    except (OSError, TimeoutError, ConnectionError, ValueError):
        return unavailable
    status = fetched.get("status")
    if status in {404, 410}:
        return lost
    if status not in (None, 200):
        return {**unavailable, "http_status": status}
    page = fetched.get("url") or url
    target = _accept_url(page, candidate.get("image_url"))
    observed = next(
        (
            item
            for item in extract_image_candidates(fetched.get("text") or "", page, identity)
            if item["image_url"] == target
        ),
        None,
    )
    return judge_product_match(identity, observed) if observed else lost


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
            conn.execute("BEGIN IMMEDIATE")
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
        ensure(conn)
        for item in items:
            key = _report_key(item)
            prior = _checkpoint(conn, manifest_hash, key)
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
    if not expected or canonical_manifest(manifest)["manifest_hash"] != expected:
        raise ValueError("manifest_hash_mismatch")
    batch = settings.PHOTO_BACKFILL_BATCH if batch is None else batch
    results = []
    processed = 0
    items = list(manifest.get("items") or [])
    for raw in items:
        if processed >= batch:
            break
        item = _bound_item(raw, execution)
        key = _report_key(item)
        with connect() as conn:
            ensure(conn)
            prior = _checkpoint(conn, expected, key)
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
                    {"evidence": _item_evidence(item, [])},
                    hold_reason="account_context_mismatch",
                )
            )
            processed += 1
            continue
        if key.startswith("unidentified:"):
            evidence = _item_evidence(item, [])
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
        evidence = _item_evidence(item, stored)
        saved = _loads(prior["result_json"], {}) if prior else {}
        if prior and prior["state"] in {"held", "failed"} and saved.get("evidence") == evidence:
            continue
        if prior and prior["state"] == "retryable" and (saved.get("next_retry_at") or 0) > _now():
            continue
        lease = _claim_apply(item, expected, key, prior)
        if not lease:
            results.append({"target_key": key, "skipped": "locked"})
            continue
        processed += 1
        stopped = Event()
        pulse = Thread(target=_pulse_apply, args=(lease, stopped), daemon=True)
        context_token = _APPLY_LEASE.set(lease)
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
            _APPLY_LEASE.reset(context_token)
            with connect() as conn:
                conn.execute("DELETE FROM photo_apply_leases WHERE scope=? AND token=?", lease)
        results.append(outcome)
    return {"results": results, "processed": processed, "coverage": _coverage(expected, items)}
