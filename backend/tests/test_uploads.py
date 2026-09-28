"""업로드 이미지 검증·변환 테스트."""

import base64
import io

import pytest
from fastapi import UploadFile

from app.api.uploads import read_images
from app.core.errors import ApiError

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _upload(filename: str, content: bytes = PNG_BYTES) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(content))


def test_ai_images_are_base64():
    images, representative = read_images([_upload("a.png")], None, as_base64=True)
    assert representative is None
    assert images[0]["mime"] == "image/png"
    assert base64.b64decode(images[0]["base64"]) == PNG_BYTES


def test_draft_images_keep_raw_bytes():
    images, representative = read_images([], _upload("rep.png"), as_base64=False)
    assert images == []
    assert representative["content"] == PNG_BYTES
    assert "base64" not in representative


def test_unnamed_uploads_are_ignored():
    assert read_images([_upload("")], _upload(""), as_base64=True) == ([], None)


def test_too_many_images(monkeypatch):
    monkeypatch.setattr("app.api.uploads.settings.MAX_IMAGES", 1)
    with pytest.raises(ApiError) as exc_info:
        read_images([_upload("a.png"), _upload("b.png")], None, as_base64=True)
    assert exc_info.value.code == "TOO_MANY_IMAGES"


def test_too_large_image_labels(monkeypatch):
    monkeypatch.setattr("app.api.uploads.settings.MAX_IMAGE_SIZE_BYTES", 4)
    with pytest.raises(ApiError) as exc_info:
        read_images([], _upload("rep.png"), as_base64=True)
    assert exc_info.value.code == "IMAGE_TOO_LARGE"
    assert exc_info.value.message.startswith("대표 이미지 'rep.png'")


def test_non_image_content_is_rejected_even_with_image_content_type():
    fake = UploadFile(
        filename="x.png",
        file=io.BytesIO(b"<svg onload=alert(1)>"),
        headers={"content-type": "image/png"},
    )
    with pytest.raises(ApiError) as exc_info:
        read_images([fake], None, as_base64=True)
    assert exc_info.value.code == "INVALID_IMAGE"
