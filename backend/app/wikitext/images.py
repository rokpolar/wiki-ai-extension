"""Helpers for uploaded and downloaded image bytes."""

SAFE_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})


def detect_image_mime(content: bytes) -> str | None:
    """Detect PNG/JPEG/GIF/WEBP MIME from signatures; otherwise return None. Do not trust
    browser/CDN Content-Type, which could disguise HTML or SVG as an image.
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
