"""업로드·다운로드한 이미지 바이트를 다루는 유틸리티."""

SAFE_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})


def detect_image_mime(content: bytes) -> str | None:
    """파일 시그니처로 이미지 MIME을 판별한다. PNG·JPEG·GIF·WEBP가 아니면 None.

    브라우저·CDN이 보낸 Content-Type은 믿지 않는다 (HTML·SVG를 이미지로 속여 올리는 것 방지).
    """
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    return None
