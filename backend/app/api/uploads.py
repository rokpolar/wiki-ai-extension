"""업로드 이미지 검증·변환.

AI 전송용은 base64 문자열로, 임시저장용은 원본 바이트로 담는다. 검증 규칙(장수·크기·MIME)은 같다.
형식은 파일 내용(시그니처)으로만 판별한다. 검증에 실패하면 ApiError(400)를 던진다. 엔드포인트가 동기 함수라 파일을 동기로 읽는다.
"""

from __future__ import annotations

import base64

from fastapi import UploadFile

from app.content.images import detect_image_mime
from app.core.config import settings
from app.core.errors import ApiError


def has_file(upload: UploadFile | None) -> bool:
    """실제로 파일이 담긴 업로드인지 (빈 multipart 항목 제외)."""
    return upload is not None and bool(upload.filename)


def named_uploads(images: list[UploadFile]) -> list[UploadFile]:
    return [image for image in images if has_file(image)]


def _read(upload: UploadFile, label: str) -> tuple[bytes, str]:
    content = upload.file.read(settings.MAX_IMAGE_SIZE_BYTES + 1)
    if len(content) > settings.MAX_IMAGE_SIZE_BYTES:
        max_mb = settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024)
        raise ApiError(
            400, "IMAGE_TOO_LARGE", f"{label} '{upload.filename}' 크기가 {max_mb}MB를 초과합니다."
        )
    mime = detect_image_mime(content)
    if mime is None:
        raise ApiError(
            400,
            "INVALID_IMAGE",
            f"{label} '{upload.filename}'은 지원하지 않는 형식입니다. "
            "PNG, JPEG, GIF, WEBP만 올릴 수 있습니다.",
        )
    return content, mime


def _read_one(upload: UploadFile | None, *, label: str, as_base64: bool) -> dict | None:
    if not has_file(upload):
        return None
    content, mime = _read(upload, label)
    payload = {"mime": mime, "filename": upload.filename}
    if as_base64:
        payload["base64"] = base64.b64encode(content).decode("ascii")
    else:
        payload["content"] = content
    return payload


def read_images(
    images: list[UploadFile],
    representative: UploadFile | None,
    *,
    as_base64: bool,
) -> tuple[list[dict], dict | None]:
    """본문 이미지 목록과 대표 이미지 1장을 검증해 (images, representative)로 반환한다."""
    uploads = named_uploads(images)
    if len(uploads) > settings.MAX_IMAGES:
        raise ApiError(
            400,
            "TOO_MANY_IMAGES",
            f"이미지는 최대 {settings.MAX_IMAGES}개까지만 업로드할 수 있습니다.",
        )
    image_payloads = [_read_one(u, label="이미지", as_base64=as_base64) for u in uploads]
    return (
        [payload for payload in image_payloads if payload],
        _read_one(representative, label="대표 이미지", as_base64=as_base64),
    )
