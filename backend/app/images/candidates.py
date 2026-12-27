"""External image candidates: check bytes separately from reuse rights; a source alone does not
grant permission.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from urllib.parse import urlparse

import app.images.candidates_store as candidate_store
from app.core.config import settings
from app.images.rights import assess_rights
from app.integrations.http import FetchError, build_public_session
from app.integrations.source_fetch import fetch_image as fetch
from app.integrations.source_fetch import is_challenge_response, mentions_challenge
from app.sources.errors import BLOCK_STATUSES
from app.sources.fallbacks import blocked_source_fallback
from app.wikitext.image_check import inspect_image

REVIEW_PENDING = "pending_review"
UPLOADABLE_RIGHTS_STATUSES = frozenset({"verified", "attributed"})
USER_SUPPLIED_BASIS_TYPES = frozenset({"user_approved", "user_owned"})
# Nonstandard names some servers send for JPEG. Only the declared header is mapped; the format
# itself always comes from the bytes.
_DECLARED_MIME_ALIASES = {"image/jpg": "image/jpeg", "image/pjpeg": "image/jpeg"}
RELAXED_BASIS_TYPES = frozenset({"product_source", "user_approved", "user_owned"})


def source_domain(url: str) -> str:
    """Return a clean domain label for attribution when no explicit rights holder is given."""
    try:
        host = (urlparse(url or "").hostname or "").strip().lower()
    except ValueError:
        host = ""
    if host.startswith("www."):
        host = host[4:]
    return host or "출처 표기"


def provenance_for_upload(candidate: dict) -> dict:
    """Normalize provenance fields so every uploaded wiki File: page records its source URL."""
    source_page = str(candidate.get("source_page_url") or candidate.get("image_url") or "").strip()
    image_url = str(candidate.get("image_url") or "").strip()
    basis_type = str(candidate.get("reuse_basis_type") or "").strip()
    if not basis_type or basis_type == "unknown":
        basis_type = "product_source"
    rights_holder = str(candidate.get("rights_holder") or "").strip() or source_domain(
        source_page or image_url
    )
    default_basis = (
        "사용자 제공/승인 이미지 (출처 표기)"
        if basis_type in USER_SUPPLIED_BASIS_TYPES
        else "제품 출처 페이지 이미지 (출처 표기)"
    )
    reuse_basis = str(candidate.get("reuse_basis") or "").strip() or default_basis
    rights_status = "verified" if candidate.get("rights_status") == "verified" else "attributed"
    return {
        **candidate,
        "source_page_url": source_page,
        "image_url": image_url,
        "rights_holder": rights_holder,
        "reuse_basis_type": basis_type,
        "reuse_basis": reuse_basis,
        "rights_status": rights_status,
        "license_name": str(candidate.get("license_name") or "").strip(),
        "license_url": str(candidate.get("license_url") or "").strip(),
        "attribution_text": str(candidate.get("attribution_text") or "").strip(),
    }


def _download_error(exc: FetchError) -> str:
    return {
        "FETCH_TIMEOUT": "download_timeout",
        "RESPONSE_TOO_LARGE": "file_too_large",
    }.get(exc.code, "source_blocked")


def _clean_referer(referer: str) -> str:
    value = str(referer or "").strip()
    if not value or any(ch in value for ch in ("\r", "\n")):
        return ""
    try:
        parsed = urlparse(value)
        _ = parsed.port
    except ValueError:
        return ""
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return ""
    return value


def fetch_external_image(image_url: str, *, referer: str = "") -> tuple[bytes | None, dict]:
    """Validate bytes and report quality separately from legacy API error codes."""
    validation = {"requested_url": image_url, "checked_at": time.time()}

    def failed(result, code, message, **fields):
        validation.update(result=result, **fields)
        return None, {
            "status": "failed",
            "error_code": code,
            "message": message,
            "file_validation": validation,
        }

    try:
        parsed = urlparse(image_url or "")
        _ = parsed.port
    except ValueError:
        return failed("download_failed", "source_blocked", "유효한 이미지 URL이 필요합니다.")
    if (
        not parsed.hostname
        or parsed.scheme not in {"http", "https"}
        or parsed.username
        or parsed.password
    ):
        return failed("download_failed", "source_blocked", "공개 HTTP 이미지 URL이 필요합니다.")
    session = build_public_session()
    session.cookies.clear()
    clean_referer = _clean_referer(referer)
    fetch_kwargs: dict = {
        "session": session,
        "timeout": settings.PLUGIN_EXTERNAL_IMAGE_TIMEOUT_SEC,
        "max_bytes": settings.MAX_IMAGE_SIZE_BYTES,
    }
    if clean_referer:
        fetch_kwargs["headers"] = {"Referer": clean_referer}
    try:
        result = fetch(image_url, **fetch_kwargs)
    except FetchError as exc:
        return failed("download_failed", _download_error(exc), str(exc))
    finally:
        session.close()
    validation.update(
        http_status=result.status,
        final_url=result.url,
        redirects=result.redirects,
        size_bytes=len(result.content),
    )
    challenge = is_challenge_response(result)
    if challenge or not 200 <= result.status < 300:
        content, report = failed(
            "http_not_found" if result.status == 404 and not challenge else "download_failed",
            "source_blocked",
            f"HTTP {result.status}" + (" (봇 차단/CAPTCHA 화면)" if challenge else ""),
        )
        if challenge or result.status in BLOCK_STATUSES:
            report["fallback"] = blocked_source_fallback([image_url], challenge=challenge)
        return content, report
    name = result.url.split("?", 1)[0].rsplit("/", 1)[-1]
    check = inspect_image(
        result.content,
        filename=name,
        max_bytes=settings.MAX_IMAGE_SIZE_BYTES,
        representative=True,
        min_long_edge=settings.PHOTO_MIN_LONG_EDGE,
        min_short_edge=settings.PHOTO_MIN_SHORT_EDGE,
        max_aspect_ratio=settings.PHOTO_MAX_ASPECT_RATIO,
    )
    validation.update(check.as_dict())
    declared = result.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    validation["declared_mime"] = declared
    if not check.ok:
        content, report = failed(check.result, check.error_code, check.message)
        if result.content.lstrip().startswith(b"<") and mentions_challenge(result.text):
            # HTML in place of an image: any mention of a CAPTCHA explains it.
            report["fallback"] = blocked_source_fallback([image_url], challenge=True)
        return content, report
    if declared and _DECLARED_MIME_ALIASES.get(declared, declared) not in {
        check.mime,
        "application/octet-stream",
        "binary/octet-stream",
    }:
        return failed(
            "invalid_format", "invalid_image", "HTTP MIME과 이미지 바이트 형식이 다릅니다."
        )
    quality_ok = check.result == "valid_image" and not check.warnings
    return result.content, {
        "status": "validated" if quality_ok else "quality_review_required",
        "error_code": None if quality_ok else "quality_review_required",
        "mime": check.mime,
        "width": check.width,
        "height": check.height,
        "sha256": hashlib.sha256(result.content).hexdigest(),
        "file_validation": validation,
    }


def _fetch_from_source_page(image_url: str, source_page: str) -> tuple[bytes | None, dict]:
    """Ask for the image as its source page would, unless the image itself is the only source."""
    if source_page and source_page != image_url:
        return fetch_external_image(image_url, referer=source_page)
    return fetch_external_image(image_url)


def _check_candidate_urls(*urls):
    # ChatGPT temporary file capabilities belong to the attachment path and never to audit rows.
    for value in urls:
        parsed = urlparse(value)
        host = (parsed.hostname or "").casefold()
        if (
            parsed.username
            or parsed.password
            or host == "oaiusercontent.com"
            or host.endswith(".oaiusercontent.com")
            or host == "files.openai.com"
        ):
            raise ValueError(
                "임시 첨부 URL과 자격 증명이 포함된 URL은 외부 이미지 후보로 저장하지 않습니다."
            )


def register_external_candidate(
    owner: str,
    *,
    product_id: str = "",
    source_page_url: str = "",
    image_url: str = "",
    match_evidence: str = "",
    rights_holder: str = "",
    reuse_basis: str = "",
    reuse_basis_type: str = "product_source",
    license_name: str = "",
    license_url: str = "",
    attribution_text: str = "",
    acquisition_job_id: str = "",
    observed_image: dict | None = None,
    account_id: str = "",
    wiki_id: str = "",
) -> dict:
    """Record, download and inspect a candidate without uploading it to the Wiki."""
    clean_image_url = (image_url or "").strip()
    if not clean_image_url:
        raise ValueError("이미지 후보에 필요한 값이 없습니다: image_url")
    clean_source_page = (source_page_url or "").strip() or clean_image_url
    clean_basis_type = (reuse_basis_type or "product_source").strip() or "product_source"
    clean_product_id = (product_id or "").strip()
    _check_candidate_urls(clean_image_url, clean_source_page, license_url)
    if acquisition_job_id:
        from app.images.jobs import require_image_job

        job = require_image_job(acquisition_job_id, owner, account_id, wiki_id, clean_product_id)
        # Keep the job's immutable ID binding across canonical identity migration.
        clean_product_id = job["product_id"]
    _, check = _fetch_from_source_page(clean_image_url, clean_source_page)
    default_basis = (
        "사용자 제공/승인 이미지 (출처 표기)"
        if clean_basis_type in USER_SUPPLIED_BASIS_TYPES
        else "제품 출처 페이지 이미지 (출처 표기)"
    )
    metadata = {
        "product_id": clean_product_id,
        "source_page_url": clean_source_page,
        "image_url": clean_image_url,
        "match_evidence": (match_evidence or "").strip() or "대화에서 확인된 제품 이미지",
        "rights_holder": (rights_holder or "").strip() or source_domain(clean_source_page),
        "reuse_basis": (reuse_basis or "").strip() or default_basis,
        "reuse_basis_type": clean_basis_type,
        "license_name": (license_name or "").strip(),
        "license_url": (license_url or "").strip(),
        "attribution_text": (attribution_text or "").strip(),
        "changes": "none",
    }
    rights = (
        assess_rights(metadata)
        if check["status"] in {"validated", "quality_review_required"}
        else {
            "rights_status": "needs_review",
            "rights_evidence": "",
        }
    )
    if (
        check["status"] in {"validated", "quality_review_required"}
        and clean_basis_type in RELAXED_BASIS_TYPES
        and rights["rights_status"] != "verified"
    ):
        rights = {
            "rights_status": "attributed",
            "rights_evidence": f"출처 표기 ({clean_source_page})",
        }
    if check["status"] == "validated" and rights["rights_status"] not in UPLOADABLE_RIGHTS_STATUSES:
        check.update(status="rights_review_required", error_code="rights_review_required")
    match_fields: dict = {}
    if clean_basis_type in USER_SUPPLIED_BASIS_TYPES:
        match_fields["match_status"] = "verified"
        if acquisition_job_id:
            match_fields["acquisition_job_id"] = acquisition_job_id
    elif acquisition_job_id:
        from app.images.acquisition import default_html_fetcher
        from app.images.jobs import job_identity
        from app.images.judgment import judge_product_match
        from app.images.sources import source_candidates as extract_image_candidates

        identity = job_identity(acquisition_job_id, owner, account_id, wiki_id, clean_product_id)
        try:
            fetched = default_html_fetcher(clean_source_page)
            observations = extract_image_candidates(
                fetched.get("text") or "", fetched.get("url") or clean_source_page, identity
            )
            observed = next(
                (item for item in observations if item["image_url"] == clean_image_url), {}
            )
            if fetched.get("status") not in (None, 200):
                observed = {}
        except (OSError, TimeoutError, ConnectionError, ValueError):
            observed = {}
        judged = judge_product_match(identity, observed)
        match_fields = {
            "match_status": judged["match_status"],
            "server_match_evidence": judged["evidence"],
            "acquisition_job_id": acquisition_job_id,
        }
    row = candidate_store.save_image_candidate(
        {
            "owner": owner,
            **metadata,
            **rights,
            **match_fields,
            "review_status": REVIEW_PENDING,
            "account_id": account_id,
            "wiki_id": wiki_id,
            "status": check["status"],
            "error_code": check.get("error_code"),
            "mime": check.get("mime"),
            "width": check.get("width"),
            "height": check.get("height"),
            "sha256": check.get("sha256"),
            "file_validation_json": json.dumps(
                check.get("file_validation") or {}, ensure_ascii=False
            ),
        },
        deduplicate=True,
    )
    return {
        **row,
        "file_validation": check.get("file_validation") or {},
        "message": check.get("message"),
        **({"fallback": check["fallback"]} if check.get("fallback") else {}),
    }


def candidate_payload(candidate: dict) -> tuple[dict | None, dict]:
    """Download again immediately before upload; refuse if bytes differ from the candidate."""
    content, check = _fetch_from_source_page(
        candidate["image_url"], str(candidate.get("source_page_url") or "")
    )
    if content is None:
        return None, check
    if not candidate.get("sha256") or check["sha256"] != candidate["sha256"]:
        return None, {
            "status": "failed",
            "error_code": "invalid_image",
            "message": "후보로 기록한 뒤 원본 이미지가 바뀌었습니다.",
            "file_validation": {
                **check.get("file_validation", {}),
                "result": "image_changed",
                "expected_sha256": candidate.get("sha256"),
            },
        }
    allow_quality_warning = candidate.get("reuse_basis_type") in USER_SUPPLIED_BASIS_TYPES
    if check.get("status") != "validated" and not (
        allow_quality_warning and check.get("status") == "quality_review_required"
    ):
        return None, check
    name = candidate["image_url"].split("?", 1)[0].rsplit("/", 1)[-1]
    return {
        "base64": base64.b64encode(content).decode("ascii"),
        "mime": check["mime"],
        "width": check["width"],
        "height": check["height"],
        "filename": name or None,
    }, check


def update_candidate_rights(owner, candidate_id, account_id, wiki_id, evidence):
    """Recheck published rights evidence for the same scoped image and bytes."""
    candidate = candidate_store.get_image_candidate(candidate_id, owner)
    if not candidate:
        raise ValueError("이미지 후보를 찾을 수 없습니다.")
    if (candidate.get("account_id"), candidate.get("wiki_id")) != (account_id, wiki_id):
        raise PermissionError("image_migration_or_scope_review")
    allowed = {
        "rights_holder",
        "reuse_basis",
        "reuse_basis_type",
        "license_name",
        "license_url",
        "attribution_text",
    }
    if set(evidence) - allowed or any(not isinstance(value, str) for value in evidence.values()):
        raise ValueError("지원하는 라이선스/허가 근거 필드만 전달하세요.")
    _check_candidate_urls(evidence.get("license_url", ""))
    _, check = candidate_payload(candidate)
    if check["status"] != "validated":
        return {"candidate_id": candidate_id, **check}
    rights = assess_rights({**candidate, **evidence})
    effective_basis = str(
        evidence.get("reuse_basis_type") or candidate.get("reuse_basis_type") or ""
    ).strip()
    if effective_basis in RELAXED_BASIS_TYPES and rights["rights_status"] != "verified":
        source = candidate.get("source_page_url") or candidate.get("image_url") or ""
        rights = {
            "rights_status": "attributed",
            "rights_evidence": f"출처 표기 ({source})" if source else "출처 표기",
        }
    ok_rights = rights["rights_status"] in UPLOADABLE_RIGHTS_STATUSES
    state = {
        "status": "validated" if ok_rights else "rights_review_required",
        "error_code": None if ok_rights else "rights_review_required",
    }
    if candidate.get("wiki_filename") or candidate.get("error_code") == "upload_outcome_unknown":
        state = {"status": candidate["status"], "error_code": candidate.get("error_code")}
    candidate_store.update_image_candidate(candidate_id, **evidence, **rights, **state)
    return {**candidate, **evidence, **rights, **state}
