"""ChatGPT가 도구 인자로 넘긴 파일을 위키 업로드용 이미지로 받는다."""

from __future__ import annotations

import base64

from app.content.images import detect_image_mime
from app.core.config import settings
from app.integrations.http import FetchError, fetch


def download_chatgpt_image(file_info: dict) -> dict:
    """ChatGPT 임시 파일 URL을 받아 업로드 함수가 쓰는 {base64, mime, filename} 모양으로 바꾼다.

    형식은 응답 헤더·요청 mime_type이 아니라 실제 바이트(파일 시그니처)로 판별한다.
    """
    url = str(file_info.get("download_url") or "").strip()
    if not url:
        raise ValueError("이미지 download_url이 없습니다.")
    result = fetch(url, timeout=20, max_bytes=settings.MAX_IMAGE_SIZE_BYTES)
    if result.status < 200 or result.status >= 300:
        raise FetchError("FILE_DOWNLOAD_FAILED", f"이미지 다운로드 실패: HTTP {result.status}")

    mime = detect_image_mime(result.content)
    if mime is None:
        raise ValueError(
            "지원하지 않는 이미지입니다. PNG, JPEG, GIF, WEBP 파일만 올릴 수 있습니다."
        )
    return {
        "base64": base64.b64encode(result.content).decode("ascii"),
        "mime": mime,
        "filename": file_info.get("file_name") or None,
    }
