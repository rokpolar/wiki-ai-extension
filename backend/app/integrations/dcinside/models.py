from dataclasses import dataclass, field


@dataclass
class DcUrlParts:
    """Gallery and post identity parsed from a DCInside post URL."""

    gallery_type: str
    gallery_id: str
    post_no: int
    canonical_url: str


@dataclass
class DcImage:
    """Metadata for one image extracted from a DC post body."""

    url: str
    order: int
    alt: str | None = None
    filename: str | None = None


@dataclass
class DcPostData:
    """Complete parsed DCInside post data."""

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
