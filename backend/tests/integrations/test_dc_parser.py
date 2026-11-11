from pathlib import Path

from app.integrations.dcinside.models import DcUrlParts
from app.integrations.dcinside.parser import parse_dc_post

FIXTURE = Path(__file__).parents[1] / "fixtures" / "dcinside" / "sff_1626743.html"


def test_parse_sff_fixture():
    """SFF 갤러리 HTML 픽스처에서 게시글·이미지·본문을 파싱하는지 검증한다."""
    html = FIXTURE.read_text(encoding="utf-8")
    parts = DcUrlParts(
        gallery_type="mgallery",
        gallery_id="sff",
        post_no=1626743,
        canonical_url="https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743",
    )
    post = parse_dc_post(html, parts)

    assert post.title == "흰둥이 슬림팬 3종 비교"
    assert post.author == "숨바꼭질"
    assert post.posted_at == "2026.05.20 17:44:01"
    assert "SFF" in post.gallery_name
    assert len(post.images) == 4
    assert len(post.attachments) == 4
    assert "IMG_2182.jpeg" in post.attachments
    assert "신분증랭각 구형 TF-12015-W" in post.body_text
    assert "[IMAGE:0]" in post.body_text
    assert post.images[0].filename == "IMG_2182.jpeg"


def test_body_text_excludes_dccon_numbers():
    """본문 텍스트에서 디시콘 번호 줄을 제외하는지 검증한다."""
    html = FIXTURE.read_text(encoding="utf-8")
    parts = DcUrlParts("mgallery", "sff", 1626743, "https://example.com")
    post = parse_dc_post(html, parts)
    lines = [line.strip() for line in post.body_text.split("\n") if line.strip()]
    assert "14" not in lines
    assert "3" not in lines or "3종" in post.body_text
