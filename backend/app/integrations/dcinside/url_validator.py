import re
from urllib.parse import parse_qs, urlparse

from app.integrations.dcinside.errors import InvalidDcUrlError
from app.integrations.dcinside.models import DcUrlParts

ALLOWED_HOSTS = {"gall.dcinside.com"}
ALLOWED_TYPES = {"mgallery", "mini", "board"}
GALLERY_ID_PATTERN = re.compile(r"^[a-z0-9_]+$")


def build_canonical_url(gallery_type: str, gallery_id: str, post_no: int) -> str:
    """Build a canonical DC post URL from gallery type, ID and post number."""
    if gallery_type == "board":
        return f"https://gall.dcinside.com/board/view/?id={gallery_id}&no={post_no}"
    return f"https://gall.dcinside.com/{gallery_type}/board/view/" f"?id={gallery_id}&no={post_no}"


def parse_dc_url(raw: str) -> DcUrlParts:
    """Validate a DCInside post URL and parse it into DcUrlParts."""
    raw = raw.strip()
    if not raw:
        raise InvalidDcUrlError("INVALID_DC_URL", "URL이 비어 있습니다.")

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise InvalidDcUrlError(
            "INVALID_DC_URL",
            "디시인사이드 gall.dcinside.com 글 URL만 지원합니다.",
        )

    path = parsed.path.rstrip("/") or "/"
    segments = [s for s in path.split("/") if s]
    if not segments or segments[0] not in ALLOWED_TYPES:
        raise InvalidDcUrlError(
            "INVALID_DC_URL",
            "지원하지 않는 디시 URL 경로입니다. "
            "/mgallery/board/view, /mini/board/view, /board/view 형식이어야 합니다.",
        )

    gallery_type = segments[0]
    valid_path = (
        segments == ["board", "view"]
        if gallery_type == "board"
        else segments == [gallery_type, "board", "view"]
    )
    if not valid_path:
        raise InvalidDcUrlError(
            "INVALID_DC_URL",
            "지원하지 않는 디시 URL 경로입니다. "
            "/mgallery/board/view, /mini/board/view, /board/view 형식이어야 합니다.",
        )

    query = parse_qs(parsed.query)
    gallery_id = (query.get("id") or [None])[0]
    post_no_raw = (query.get("no") or [None])[0]

    if not gallery_id or not post_no_raw:
        raise InvalidDcUrlError("MISSING_PARAMS", "id와 no 쿼리 파라미터가 필요합니다.")

    if not GALLERY_ID_PATTERN.match(gallery_id):
        raise InvalidDcUrlError(
            "INVALID_GALLERY_ID", f"갤러리 id 형식이 올바르지 않습니다: {gallery_id}"
        )

    try:
        post_no = int(post_no_raw)
    except ValueError as exc:
        raise InvalidDcUrlError("INVALID_POST_NO", "no는 양의 정수여야 합니다.") from exc

    if post_no <= 0:
        raise InvalidDcUrlError("INVALID_POST_NO", "no는 양의 정수여야 합니다.")

    canonical = build_canonical_url(gallery_type, gallery_id, post_no)
    return DcUrlParts(
        gallery_type=gallery_type,
        gallery_id=gallery_id,
        post_no=post_no,
        canonical_url=canonical,
    )
