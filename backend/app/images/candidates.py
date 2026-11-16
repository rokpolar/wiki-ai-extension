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
from app.integrations.http import FetchError, build_public_session, fetch
from app.wikitext.image_check import inspect_image

REVIEW_PENDING = "pending_review"


def _download_error(exc: FetchError) -> str:
    return {
        "FETCH_TIMEOUT": "download_timeout",
        "RESPONSE_TOO_LARGE": "file_too_large",
    }.get(exc.code, "source_blocked")


def fetch_external_image(image_url: str) -> tuple[bytes | None, dict]:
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
    try:
        result = fetch(
            image_url,
            session=session,
            timeout=settings.PLUGIN_EXTERNAL_IMAGE_TIMEOUT_SEC,
            max_bytes=settings.MAX_IMAGE_SIZE_BYTES,
        )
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
    if not 200 <= result.status < 300:
        return failed(
            "http_not_found" if result.status == 404 else "download_failed",
            "source_blocked",
            f"HTTP {result.status}",
        )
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
        return failed(check.result, check.error_code, check.message)
    if declared and declared not in {check.mime, "application/octet-stream", "binary/octet-stream"}:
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
    product_id: str,
    source_page_url: str,
    image_url: str,
    match_evidence: str,
    rights_holder: str,
    reuse_basis: str,
    reuse_basis_type: str = "unknown",
    license_name: str = "",
    license_url: str = "",
    attribution_text: str = "",
    acquisition_job_id: str = "",
    observed_image: dict | None = None,
    account_id: str = "",
    wiki_id: str = "",
) -> dict:
    """Record, download and inspect a candidate without uploading it to the Wiki."""
    required = {
        "product_id": product_id,
        "source_page_url": source_page_url,
        "image_url": image_url,
        "match_evidence": match_evidence,
        "rights_holder": rights_holder,
        "reuse_basis": reuse_basis,
    }
    missing = [key for key, value in required.items() if not (value or "").strip()]
    if missing:
        raise ValueError(f"이미지 후보에 필요한 값이 없습니다: {', '.join(missing)}")
    _check_candidate_urls(image_url, source_page_url, license_url)
    if acquisition_job_id:
        from app.images.jobs import require_image_job

        job = require_image_job(acquisition_job_id, owner, account_id, wiki_id, product_id.strip())
        # Keep the job's immutable ID binding across canonical identity migration.
        required["product_id"] = job["product_id"]
    _, check = fetch_external_image(image_url.strip())
    metadata = {
        **{key: value.strip() for key, value in required.items()},
        "reuse_basis_type": reuse_basis_type.strip(),
        "license_name": license_name.strip(),
        "license_url": license_url.strip(),
        "attribution_text": attribution_text.strip(),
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
    if check["status"] == "validated" and rights["rights_status"] != "verified":
        check.update(status="rights_review_required", error_code="rights_review_required")
    match_fields = {}
    if acquisition_job_id:
        from app.images.acquisition import default_html_fetcher
        from app.images.jobs import job_identity
        from app.images.judgment import judge_product_match
        from app.images.sources import source_candidates as extract_image_candidates

        identity = job_identity(acquisition_job_id, owner, account_id, wiki_id, product_id.strip())
        try:
            fetched = default_html_fetcher(source_page_url)
            observations = extract_image_candidates(
                fetched.get("text") or "", fetched.get("url") or source_page_url, identity
            )
            observed = next(
                (item for item in observations if item["image_url"] == image_url.strip()), {}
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
    }


def candidate_payload(candidate: dict) -> tuple[dict | None, dict]:
    """Download again immediately before upload; refuse if bytes differ from the candidate."""
    content, check = fetch_external_image(candidate["image_url"])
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
    if check.get("status") != "validated":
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
    state = {
        "status": "validated"
        if rights["rights_status"] == "verified"
        else "rights_review_required",
        "error_code": None if rights["rights_status"] == "verified" else "rights_review_required",
    }
    if candidate.get("wiki_filename") or candidate.get("error_code") == "upload_outcome_unknown":
        state = {"status": candidate["status"], "error_code": candidate.get("error_code")}
    candidate_store.update_image_candidate(candidate_id, **evidence, **rights, **state)
    return {**candidate, **evidence, **rights, **state}
