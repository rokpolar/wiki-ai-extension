import base64

from fastapi import UploadFile

from ai_client import detect_image_mime
from config import settings


async def read_uploaded_images(
    images: list[UploadFile],
) -> tuple[list[dict] | None, str | None, str | None]:
    """업로드 이미지를 검증·인코딩하고 데이터 목록 또는 오류를 반환한다."""
    valid = [img for img in images if img.filename]
    if len(valid) > settings.MAX_IMAGES:
        return None, "TOO_MANY_IMAGES", f"이미지는 최대 {settings.MAX_IMAGES}개까지만 업로드할 수 있습니다."

    max_mb = settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024)
    images_data: list[dict] = []
    for img in valid:
        content = await img.read()
        if len(content) > settings.MAX_IMAGE_SIZE_BYTES:
            return None, "IMAGE_TOO_LARGE", f"이미지 '{img.filename}' 크기가 {max_mb}MB를 초과합니다."
        images_data.append({
            "mime": detect_image_mime(content, img.content_type),
            "base64": base64.b64encode(content).decode("utf-8"),
        })
    return images_data, None, None
