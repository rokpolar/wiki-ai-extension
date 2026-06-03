import json

import pytest

from ai_client import _parse_json_response, detect_image_mime


def test_detect_image_mime_from_content_type():
    """Content-Type 헤더로 이미지 MIME을 판별하는지 검증한다."""
    assert detect_image_mime(b"", "image/png") == "image/png"


def test_detect_image_mime_from_bytes():
    """파일 바이트 시그니처로 이미지 MIME을 판별하는지 검증한다."""
    # minimal PNG header
    png_header = b"\x89PNG\r\n\x1a\n"
    assert detect_image_mime(png_header) == "image/png"


def test_parse_json_response_plain():
    """순수 JSON 문자열을 파싱하는지 검증한다."""
    data = _parse_json_response('{"title": "테스트", "fields": {"a": "1"}}')
    assert data["title"] == "테스트"


def test_parse_json_response_markdown_block():
    """마크다운 코드 블록 안의 JSON을 파싱하는지 검증한다."""
    raw = '```json\n{"title": "x", "fields": {}}\n```'
    data = _parse_json_response(raw)
    assert data["title"] == "x"


def test_parse_json_response_invalid_raises():
    """잘못된 JSON은 JSONDecodeError를 발생시키는지 검증한다."""
    with pytest.raises(json.JSONDecodeError):
        _parse_json_response("not json")
