"""외부 공개 이미지 URL을 후보로 받아 두고, 사람이 허가한 것만 올린다.

ChatGPT 첨부파일 경로와 섞지 않는다. 외부 URL에 file_id를 만들어 붙이지 않는다.
다운로드에는 위키 쿠키를 쓰지 않고, SSRF 방어가 있는 fetch()만 쓴다.
공식 사이트에서 왔다는 사실만으로 재사용 가능으로 확정하지 않는다 (review_status=pending_review).
"""

from __future__ import annotations

import base64
import hashlib

from app.content.image_check import inspect_image
from app.core.config import settings
from app.integrations.http import FetchError, build_public_session, fetch
from app.plugin import store

REVIEW_PENDING = "pending_review"
REVIEW_APPROVED = "approved_by_user"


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
    _, check = fetch_external_image(image_url.strip())
    row = store.save_image_candidate(
        {
            "owner": owner,
            **{key: value.strip() for key, value in required.items()},
            "review_status": REVIEW_PENDING,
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
    if candidate.get("sha256") and check["sha256"] != candidate["sha256"]:
        return None, {
            "status": "failed",
            "error_code": "invalid_image",
            "message": "후보로 기록한 뒤 원본 이미지가 바뀌었습니다.",
        }
    name = candidate["image_url"].split("?", 1)[0].rsplit("/", 1)[-1]
    return {
        "base64": base64.b64encode(content).decode("ascii"),
        "mime": check["mime"],
        "filename": name or None,
    }, check
