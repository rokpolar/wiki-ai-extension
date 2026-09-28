"""이미지 MIME 판별 테스트."""

from app.content.images import detect_image_mime


def test_detect_image_mime_from_content_type():
    """Content-Type 헤더로 이미지 MIME을 판별하는지 검증한다."""
    assert detect_image_mime(b"", "image/png") == "image/png"


def test_detect_image_mime_from_bytes():
    """파일 바이트 시그니처로 이미지 MIME을 판별하는지 검증한다."""
    assert detect_image_mime(b"\x89PNG\r\n\x1a\n") == "image/png"


def test_detect_image_mime_ignores_non_image_content_type():
    """이미지가 아닌 Content-Type은 무시하고 시그니처를 보는지 검증한다."""
    assert detect_image_mime(b"\xff\xd8\xff\xe0", "text/html") == "image/jpeg"


def test_detect_image_mime_webp():
    """RIFF/WEBP 시그니처를 인식하는지 검증한다."""
    assert detect_image_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"


def test_detect_image_mime_defaults_to_jpeg():
    """판별할 수 없는 바이트는 jpeg로 간주하는지 검증한다."""
    assert detect_image_mime(b"unknown-bytes") == "image/jpeg"
