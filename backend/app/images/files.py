"""ChatGPT가 도구 인자로 넘긴 파일을 위키 업로드용 이미지로 받는다."""

from __future__ import annotations

import base64

from app.core.config import settings
from app.integrations.http import FetchError, fetch
from app.wikitext.image_check import inspect_image


class ImageRejected(ValueError):
    """이미지 바이트가 업로드 조건을 만족하지 않는다. error_code로 원인을 구분한다."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code


def download_chatgpt_image(file_info: dict) -> dict:
    """ChatGPT 임시 파일 URL을 받아 업로드 함수가 쓰는 {base64, mime, filename} 모양으로 바꾼다.

    형식은 응답 헤더·요청 mime_type이 아니라 실제 바이트(파일 시그니처와 구조)로 판별한다.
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
