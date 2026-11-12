"""Receive files supplied through ChatGPT tool arguments as images for Wiki upload."""

from __future__ import annotations

import base64

from app.core.config import settings
from app.integrations.http import FetchError, fetch
from app.wikitext.image_check import inspect_image


class ImageRejected(ValueError):
    """Image bytes fail upload requirements; error_code identifies the cause."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code


def download_chatgpt_image(file_info: dict) -> dict:
    """Download a temporary ChatGPT file URL as {base64, mime, filename} for the upload
    function. Detect format from actual signatures and structure, not response headers or
    requested mime_type.
    """
    url = str(file_info.get("download_url") or "").strip()
    if not url:
        raise ImageRejected("invalid_image", "이미지 download_url이 없습니다.")
    try:
        result = fetch(url, timeout=20, max_bytes=settings.MAX_IMAGE_SIZE_BYTES)
    except FetchError as exc:
        code = {"FETCH_TIMEOUT": "download_timeout", "RESPONSE_TOO_LARGE": "file_too_large"}.get(
            exc.code, "source_blocked"
        )
        raise ImageRejected(code, str(exc)) from exc
    if result.status < 200 or result.status >= 300:
        raise ImageRejected("source_blocked", f"이미지 다운로드 실패: HTTP {result.status}")

    filename = file_info.get("file_name") or None
    check = inspect_image(
        result.content, filename=filename, max_bytes=settings.MAX_IMAGE_SIZE_BYTES
    )
    if not check.ok:
        raise ImageRejected(check.error_code or "invalid_image", check.message)
    return {
        "base64": base64.b64encode(result.content).decode("ascii"),
        "mime": check.mime,
        "filename": filename,
        "width": check.width,
        "height": check.height,
    }
