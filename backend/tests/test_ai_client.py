import json

import pytest

from ai_client import _parse_json_response, detect_image_mime


def test_detect_image_mime_from_content_type():
    assert detect_image_mime(b"", "image/png") == "image/png"


def test_detect_image_mime_from_bytes():
    # minimal PNG header
    png_header = b"\x89PNG\r\n\x1a\n"
    assert detect_image_mime(png_header) == "image/png"


def test_parse_json_response_plain():
    data = _parse_json_response('{"title": "테스트", "fields": {"a": "1"}}')
    assert data["title"] == "테스트"


def test_parse_json_response_markdown_block():
    raw = '```json\n{"title": "x", "fields": {}}\n```'
    data = _parse_json_response(raw)
    assert data["title"] == "x"


def test_parse_json_response_invalid_raises():
    with pytest.raises(json.JSONDecodeError):
        _parse_json_response("not json")
