import base64

from fastapi import UploadFile

from ai_client import detect_image_mime
from config import settings


async def _read_single_image(
    img: UploadFile,
    *,
    label: str,
) -> tuple[dict | None, str | None, str | None]:
    """단일 업로드 이미지를 검증·인코딩한다."""
    if not img.filename:
        return None, None, None

    max_mb = settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024)
    content = await img.read()
    if len(content) > settings.MAX_IMAGE_SIZE_BYTES:
        return None, "IMAGE_TOO_LARGE", f"{label} '{img.filename}' 크기가 {max_mb}MB를 초과합니다."

    return {
        "mime": detect_image_mime(content, img.content_type),
        "base64": base64.b64encode(content).decode("utf-8"),
        "filename": img.filename,
    }, None, None


async def read_uploaded_images(
    images: list[UploadFile],
) -> tuple[list[dict] | None, str | None, str | None]:
    """업로드 이미지를 검증·인코딩하고 데이터 목록 또는 오류를 반환한다."""
    valid = [img for img in images if img.filename]
    if len(valid) > settings.MAX_IMAGES:
        return None, "TOO_MANY_IMAGES", f"이미지는 최대 {settings.MAX_IMAGES}개까지만 업로드할 수 있습니다."

    images_data: list[dict] = []
    for img in valid:
        image_data, code, msg = await _read_single_image(img, label="이미지")
        if code:
            return None, code, msg
        if image_data:
            images_data.append(image_data)
    return images_data, None, None


async def read_representative_image(
    image: UploadFile | None,
) -> tuple[dict | None, str | None, str | None]:
    """대표 이미지 1장을 검증·인코딩한다."""
    if image is None or not image.filename:
        return None, None, None
    return await _read_single_image(image, label="대표 이미지")


async def _read_single_image_bytes(
    img: UploadFile,
    *,
    label: str,
) -> tuple[dict | None, str | None, str | None]:
    """단일 업로드 이미지를 검증하고 원본 바이트를 반환한다."""
    if not img.filename:
        return None, None, None

    max_mb = settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024)
    content = await img.read()
    if len(content) > settings.MAX_IMAGE_SIZE_BYTES:
        return None, "IMAGE_TOO_LARGE", f"{label} '{img.filename}' 크기가 {max_mb}MB를 초과합니다."

    return {
        "mime": detect_image_mime(content, img.content_type),
        "content": content,
        "filename": img.filename,
    }, None, None


async def read_draft_uploaded_images(
    images: list[UploadFile],
) -> tuple[list[dict] | None, str | None, str | None]:
    """임시저장용 업로드 이미지를 검증하고 원본 바이트 목록을 반환한다."""
    valid = [img for img in images if img.filename]
    if len(valid) > settings.MAX_IMAGES:
        return None, "TOO_MANY_IMAGES", f"이미지는 최대 {settings.MAX_IMAGES}개까지만 업로드할 수 있습니다."

    images_data: list[dict] = []
    for img in valid:
        image_data, code, msg = await _read_single_image_bytes(img, label="이미지")
        if code:
            return None, code, msg
        if image_data:
            images_data.append(image_data)
    return images_data, None, None


async def read_draft_representative_image(
    image: UploadFile | None,
) -> tuple[dict | None, str | None, str | None]:
    """임시저장용 대표 이미지 1장을 검증하고 원본 바이트를 반환한다."""
    if image is None or not image.filename:
        return None, None, None
    return await _read_single_image_bytes(image, label="대표 이미지")
