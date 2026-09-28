from dataclasses import dataclass, field


@dataclass
class DcUrlParts:
    """파싱된 디시인사이드 글 URL의 갤러리·게시글 식별 정보."""

    gallery_type: str
    gallery_id: str
    post_no: int
    canonical_url: str


@dataclass
class DcImage:
    """디시 글 본문에서 추출한 이미지 한 장의 메타데이터."""

    url: str
    order: int
    alt: str | None = None
    filename: str | None = None


@dataclass
class DcPostData:
    """디시인사이드 게시글 파싱 결과 전체."""

    source_url: str
    gallery_id: str
    gallery_type: str
    post_no: int
    title: str
    gallery_name: str
    author: str
    posted_at: str
    body_text: str
    author_uid: str | None = None
    images: list[DcImage] = field(default_factory=list)
    attachments: list[str] = field(default_factory=list)
