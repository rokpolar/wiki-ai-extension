import pytest

from app.integrations.dcinside.errors import InvalidDcUrlError
from app.integrations.dcinside.url_validator import build_canonical_url, parse_dc_url


def test_parse_valid_mgallery_url():
    """미니 갤러리 URL을 파싱해 canonical URL을 만드는지 검증한다."""
    parts = parse_dc_url("https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743")
    assert parts.gallery_type == "mgallery"
    assert parts.gallery_id == "sff"
    assert parts.post_no == 1626743
    assert parts.canonical_url == build_canonical_url("mgallery", "sff", 1626743)


def test_parse_valid_board_url():
    """일반 갤러리 URL을 파싱하는지 검증한다."""
    parts = parse_dc_url("https://gall.dcinside.com/board/view/?id=programming&no=1")
    assert parts.gallery_type == "board"
    assert parts.gallery_id == "programming"
    assert parts.post_no == 1
    assert parts.canonical_url == "https://gall.dcinside.com/board/view/?id=programming&no=1"


def test_reject_malformed_mgallery_path():
    """잘못된 mgallery 경로는 INVALID_DC_URL 오류를 반환하는지 검증한다."""
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://gall.dcinside.com/mgallery/view/?id=sff&no=1")
    assert exc.value.code == "INVALID_DC_URL"


def test_reject_non_dc_host():
    """디시인사이드가 아닌 호스트는 거부하는지 검증한다."""
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://example.com/board/view/?id=sff&no=1")
    assert exc.value.code == "INVALID_DC_URL"


def test_reject_missing_no():
    """게시글 번호(no)가 없으면 MISSING_PARAMS 오류를 반환하는지 검증한다."""
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://gall.dcinside.com/mgallery/board/view/?id=sff")
    assert exc.value.code == "MISSING_PARAMS"


def test_reject_invalid_post_no():
    """0 이하 게시글 번호는 INVALID_POST_NO 오류를 반환하는지 검증한다."""
    with pytest.raises(InvalidDcUrlError) as exc:
        parse_dc_url("https://gall.dcinside.com/mgallery/board/view/?id=sff&no=0")
    assert exc.value.code == "INVALID_POST_NO"
