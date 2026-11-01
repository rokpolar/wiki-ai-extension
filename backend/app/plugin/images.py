"""외부 이미지 후보: 바이트 검사와 재사용 권리를 분리한다. 출처만으로 허가하지 않는다."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import urlparse

from app.content.image_check import inspect_image
from app.core.config import settings
from app.integrations.http import FetchError, build_public_session, fetch
from app.plugin import store
from app.plugin.image_rights import assess_rights

REVIEW_PENDING = "pending_review"


def _download_error(exc: FetchError) -> str:
    return {
        "FETCH_TIMEOUT": "download_timeout",
        "RESPONSE_TOO_LARGE": "file_too_large",
    }.get(exc.code, "source_blocked")


def fetch_external_image(image_url: str) -> tuple[bytes | None, dict]:
    """외부 이미지를 받아 검사한다. (bytes, 상태 dict). 실패하면 bytes는 None."""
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
        return None, {"status": "failed", "error_code": _download_error(exc), "message": str(exc)}
    finally:
        session.close()
    if result.status < 200 or result.status >= 300:
        return None, {
            "status": "failed",
            "error_code": "source_blocked",
            "message": f"HTTP {result.status}",
        }
    name = image_url.split("?", 1)[0].rsplit("/", 1)[-1]
    check = inspect_image(result.content, filename=name, max_bytes=settings.MAX_IMAGE_SIZE_BYTES)
    if not check.ok:
        return None, {"status": "failed", "error_code": check.error_code, "message": check.message}
    return result.content, {
        "status": "validated",
        "error_code": None,
        "mime": check.mime,
        "width": check.width,
        "height": check.height,
        "sha256": hashlib.sha256(result.content).hexdigest(),
    }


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
    """후보를 기록한다. 내려받아 검사까지만 하고 위키에는 올리지 않는다."""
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
    # ChatGPT temporary file capabilities belong to the attachment path and never to audit rows.
    for value in (image_url, source_page_url, license_url):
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
    if acquisition_job_id:
        from app.plugin.photo_acquisition import require_image_job

        require_image_job(acquisition_job_id, owner, account_id, wiki_id, product_id.strip())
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
        if check["status"] == "validated"
        else {
            "rights_status": "needs_review",
            "rights_evidence": "",
        }
    )
    if check["status"] == "validated" and rights["rights_status"] != "verified":
        check.update(status="rights_review_required", error_code="rights_review_required")
    match_fields = {}
    if acquisition_job_id:
        from app.plugin.photo_acquisition import (
            default_html_fetcher,
            job_identity,
            judge_product_match,
            parse_html_observation,
        )

        identity = job_identity(acquisition_job_id, owner, account_id, wiki_id, product_id.strip())
        try:
            fetched = default_html_fetcher(source_page_url)
            observed = parse_html_observation(
                fetched.get("text") or "", fetched.get("url") or source_page_url, identity
            )
        except (OSError, TimeoutError, ConnectionError, ValueError):
            observed = {}
        judged = judge_product_match(identity, observed)
        match_fields = {
            "match_status": judged["match_status"],
            "server_match_evidence": judged["evidence"],
            "acquisition_job_id": acquisition_job_id,
        }
    row = store.save_image_candidate(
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
        }
    )
    return {**row, "message": check.get("message")}


def candidate_payload(candidate: dict) -> tuple[dict | None, dict]:
    """업로드 직전에 다시 받는다. 후보 때와 내용이 다르면 올리지 않는다."""
    content, check = fetch_external_image(candidate["image_url"])
    if content is None:
        return None, check
    if not candidate.get("sha256") or check["sha256"] != candidate["sha256"]:
        return None, {
            "status": "failed",
            "error_code": "invalid_image",
            "message": "후보로 기록한 뒤 원본 이미지가 바뀌었습니다.",
        }
    name = candidate["image_url"].split("?", 1)[0].rsplit("/", 1)[-1]
    return {
        "base64": base64.b64encode(content).decode("ascii"),
        "mime": check["mime"],
        "width": check["width"],
        "height": check["height"],
        "filename": name or None,
    }, check
