"""이미지 MIME 판별 테스트 — 파일 시그니처만 믿는다."""

import pytest

from app.wikitext.images import detect_image_mime


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"GIF89a", "image/gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
    ],
)
def test_detects_supported_signatures(content, expected):
    assert detect_image_mime(content) == expected


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"unknown-bytes",
        b"<html><script>alert(1)</script>",
        b'<svg xmlns="http://www.w3.org/2000/svg">',
    ],
)
def test_rejects_everything_else(content):
    assert detect_image_mime(content) is None
