import pytest

from dcinside.errors import InvalidDcUrlError
from dcinside.url_validator import build_canonical_url, parse_dc_url


def test_parse_valid_mgallery_url():
    parts = parse_dc_url("https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743")
    assert parts.gallery_type == "mgallery"
    assert parts.gallery_id == "sff"
    assert parts.post_no == 1626743
    assert parts.canonical_url == build_canonical_url("mgallery", "sff", 1626743)


def test_parse_valid_board_url():
    parts = parse_dc_url("https://gall.dcinside.com/board/view/?id=programming&no=1")
    assert parts.gallery_type == "board"
    assert parts.gallery_id == "programming"
    assert parts.post_no == 1
    assert parts.canonical_url == "https://gall.dcinside.com/board/view/?id=programming&no=1"


def test_reject_malformed_mgallery_path():
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://gall.dcinside.com/mgallery/view/?id=sff&no=1")
    assert exc.value.code == "INVALID_DC_URL"


def test_reject_non_dc_host():
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://example.com/board/view/?id=sff&no=1")
    assert exc.value.code == "INVALID_DC_URL"


def test_reject_missing_no():
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://gall.dcinside.com/mgallery/board/view/?id=sff")
    assert exc.value.code == "MISSING_PARAMS"


def test_reject_invalid_post_no():
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://gall.dcinside.com/mgallery/board/view/?id=sff&no=0")
    assert exc.value.code == "INVALID_POST_NO"
