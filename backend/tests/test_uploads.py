"""업로드 이미지 검증·변환 테스트."""

import asyncio
import base64
import io

from fastapi import UploadFile

from app.api.uploads import (
    read_draft_representative_image,
    read_draft_uploaded_images,
    read_representative_image,
    read_uploaded_images,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _upload(filename: str, content: bytes = PNG_BYTES) -> UploadFile:
    """테스트용 UploadFile을 만든다."""
    return UploadFile(filename=filename, file=io.BytesIO(content))


def _run(coro):
    """비동기 리더 함수를 동기 테스트에서 실행한다."""
    return asyncio.run(coro)


def test_read_uploaded_images_encodes_base64():
    """AI 전송용 이미지는 base64 문자열로 담기는지 검증한다."""
    images, code, _ = _run(read_uploaded_images([_upload("a.png")]))

    assert code is None
    assert len(images) == 1
    assert images[0]["mime"] == "image/png"
    assert base64.b64decode(images[0]["base64"]) == PNG_BYTES


def test_read_draft_uploaded_images_keeps_raw_bytes():
    """임시저장용 이미지는 원본 바이트로 담기는지 검증한다."""
    images, code, _ = _run(read_draft_uploaded_images([_upload("a.png")]))

    assert code is None
    assert images[0]["content"] == PNG_BYTES
    assert "base64" not in images[0]


def test_read_uploaded_images_skips_unnamed_uploads():
    """파일명이 없는 빈 업로드 항목은 무시하는지 검증한다."""
    images, code, _ = _run(read_uploaded_images([_upload("")]))

    assert code is None
    assert images == []


def test_read_uploaded_images_rejects_too_many(monkeypatch):
    """장수 제한을 넘으면 TOO_MANY_IMAGES 오류를 반환하는지 검증한다."""
    monkeypatch.setattr("app.api.uploads.settings.MAX_IMAGES", 1)

    images, code, message = _run(read_uploaded_images([_upload("a.png"), _upload("b.png")]))

    assert images is None
    assert code == "TOO_MANY_IMAGES"
    assert "1개" in message


def test_read_uploaded_images_rejects_too_large(monkeypatch):
    """크기 제한을 넘으면 IMAGE_TOO_LARGE 오류를 반환하는지 검증한다."""
    monkeypatch.setattr("app.api.uploads.settings.MAX_IMAGE_SIZE_BYTES", 4)

    images, code, message = _run(read_uploaded_images([_upload("big.png")]))

    assert images is None
    assert code == "IMAGE_TOO_LARGE"
    assert "big.png" in message


def test_read_representative_image_labels_error(monkeypatch):
    """대표 이미지 오류 메시지에 '대표 이미지' 라벨이 붙는지 검증한다."""
    monkeypatch.setattr("app.api.uploads.settings.MAX_IMAGE_SIZE_BYTES", 4)

    _, code, message = _run(read_representative_image(_upload("rep.png")))

    assert code == "IMAGE_TOO_LARGE"
    assert message.startswith("대표 이미지")


def test_read_representative_image_allows_missing():
    """대표 이미지가 없으면 오류 없이 None을 반환하는지 검증한다."""
    assert _run(read_representative_image(None)) == (None, None, None)
    assert _run(read_draft_representative_image(None)) == (None, None, None)
