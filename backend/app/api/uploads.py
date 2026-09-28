"""업로드 이미지 검증·변환.

AI 전송용은 base64 문자열로, 임시저장용은 원본 바이트로 담아야 해서 담는 모양만 다르다.
검증 규칙(장수 제한·크기 제한·MIME 판별)은 모두 공유한다.

각 함수는 (데이터, 오류코드, 오류메시지) 3-튜플을 반환하며, 오류코드가 있으면 데이터는 None이다.
"""

import base64
from collections.abc import Callable

from fastapi import UploadFile

from app.content.images import detect_image_mime
from app.core.config import settings

# (데이터, 오류코드, 오류메시지)
ReadResult = tuple[dict | None, str | None, str | None]
ReadListResult = tuple[list[dict] | None, str | None, str | None]

AI_IMAGE_LABEL = "이미지"
REPRESENTATIVE_LABEL = "대표 이미지"


def _base64_payload(content: bytes, upload: UploadFile) -> dict:
    """AI 전송용 — 이미지를 base64 문자열로 담는다."""
    return {
        "mime": detect_image_mime(content, upload.content_type),
        "base64": base64.b64encode(content).decode("utf-8"),
        "filename": upload.filename,
    }


def _raw_bytes_payload(content: bytes, upload: UploadFile) -> dict:
    """임시저장용 — 이미지를 원본 바이트로 담는다."""
    return {
        "mime": detect_image_mime(content, upload.content_type),
        "content": content,
        "filename": upload.filename,
    }


def _named_uploads(images: list[UploadFile]) -> list[UploadFile]:
    """파일명이 있는(실제로 파일이 담긴) 업로드만 남긴다."""
    return [image for image in images if image.filename]


async def _read_one(
    upload: UploadFile,
    *,
    label: str,
    to_payload: Callable[[bytes, UploadFile], dict],
) -> ReadResult:
    """업로드 한 장을 크기 검증 후 지정한 모양으로 변환한다."""
    if not upload.filename:
        return None, None, None

    content = await upload.read()
    if len(content) > settings.MAX_IMAGE_SIZE_BYTES:
        max_mb = settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024)
        return (
            None,
            "IMAGE_TOO_LARGE",
            f"{label} '{upload.filename}' 크기가 {max_mb}MB를 초과합니다.",
        )

    return to_payload(content, upload), None, None


async def _read_many(
    images: list[UploadFile],
    *,
    to_payload: Callable[[bytes, UploadFile], dict],
) -> ReadListResult:
    """업로드 여러 장을 장수 제한까지 확인하고 순서대로 변환한다."""
    uploads = _named_uploads(images)
    if len(uploads) > settings.MAX_IMAGES:
        return (
            None,
            "TOO_MANY_IMAGES",
            f"이미지는 최대 {settings.MAX_IMAGES}개까지만 업로드할 수 있습니다.",
        )

    images_data: list[dict] = []
    for upload in uploads:
        image_data, code, message = await _read_one(
            upload, label=AI_IMAGE_LABEL, to_payload=to_payload
        )
        if code:
            return None, code, message
        if image_data:
            images_data.append(image_data)
    return images_data, None, None


async def _read_representative(
    image: UploadFile | None,
    *,
    to_payload: Callable[[bytes, UploadFile], dict],
) -> ReadResult:
    """대표 이미지 1장을 변환한다. 업로드가 없으면 값 없이 성공으로 본다."""
    if image is None or not image.filename:
        return None, None, None
    return await _read_one(image, label=REPRESENTATIVE_LABEL, to_payload=to_payload)


async def read_uploaded_images(images: list[UploadFile]) -> ReadListResult:
    """AI에 전송할 업로드 이미지를 검증·base64 인코딩한다."""
    return await _read_many(images, to_payload=_base64_payload)


async def read_representative_image(image: UploadFile | None) -> ReadResult:
    """AI에 전송할 대표 이미지 1장을 검증·base64 인코딩한다."""
    return await _read_representative(image, to_payload=_base64_payload)


async def read_draft_uploaded_images(images: list[UploadFile]) -> ReadListResult:
    """임시저장용 업로드 이미지를 검증하고 원본 바이트로 담는다."""
    return await _read_many(images, to_payload=_raw_bytes_payload)


async def read_draft_representative_image(image: UploadFile | None) -> ReadResult:
    """임시저장용 대표 이미지 1장을 검증하고 원본 바이트로 담는다."""
    return await _read_representative(image, to_payload=_raw_bytes_payload)
