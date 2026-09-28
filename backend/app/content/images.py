"""업로드·다운로드한 이미지 바이트를 다루는 유틸리티."""


def detect_image_mime(content: bytes, content_type: str | None = None) -> str:
    """바이트 시그니처와 Content-Type으로 이미지 MIME을 판별한다.

    Content-Type을 신뢰할 수 없는 경우(디시 CDN 등)를 대비해 파일 시그니처를 함께 본다.
    판별할 수 없으면 image/jpeg로 간주한다.
    """
    if content_type and content_type.startswith("image/"):
        return content_type
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"
