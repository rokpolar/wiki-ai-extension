import re

from bs4 import BeautifulSoup, NavigableString, Tag

from app.integrations.dcinside.errors import DcParseError
from app.integrations.dcinside.images import match_attachment_filenames, resolve_image_url
from app.integrations.dcinside.models import DcImage, DcPostData, DcUrlParts

DCCON_SRC_MARKERS = ("dccon.php", "dcimg.dcinside.com/dccon")
SKIP_IMG_ALT_PATTERN = re.compile(r"^\d{1,3}$")


def _extract_gallery_name(page_title: str, fallback_id: str) -> str:
    """Extract the gallery display name from the HTML page title."""
    if " - " in page_title:
        return page_title.rsplit(" - ", 1)[-1].strip()
    return fallback_id


def _is_dccon_image(img: Tag) -> bool:
    """Detect DC emoticons and loading placeholders in image tags."""
    src = (img.get("src") or "").lower()
    if any(marker in src for marker in DCCON_SRC_MARKERS):
        return True
    alt = (img.get("alt") or "").strip()
    return bool(SKIP_IMG_ALT_PATTERN.match(alt))


def _extract_attachments(soup: BeautifulSoup) -> list[tuple[str, str]]:
    """Extract attachment download URLs and filenames from HTML."""
    attachments: list[tuple[str, str]] = []
    for link in soup.select(".appending_file a[href]"):
        href = link.get("href") or ""
        filename = link.get_text(strip=True)
        if "download.php" in href and filename:
            attachments.append((href, filename))
    return attachments


def _walk_write_div(write_div: Tag) -> tuple[str, list[DcImage]]:
    """Walk write_div to collect body text and images. Insert [IMAGE:n] markers at image
    positions to retain order for AI consumers.
    """
    lines: list[str] = []
    images: list[DcImage] = []

    def append_line(text: str) -> None:
        text = text.strip()
        if text and (not lines or lines[-1] != text):
            lines.append(text)

    def append_break() -> None:
        if lines and lines[-1] != "":
            lines.append("")

    def image_marker(img: Tag) -> str | None:
        """Add body images and return their marker; return None for emoticons/placeholders."""
        if _is_dccon_image(img):
            return None
        url = resolve_image_url(img.get("src"), img.get("data-original"))
        if not url:
            return None
        order = len(images)
        images.append(DcImage(url=url, order=order, alt=img.get("alt")))
        return f"[IMAGE:{order}]"

    def handle_paragraph(node: Tag) -> None:
        parts: list[str] = []
        for child in node.children:
            if isinstance(child, NavigableString):
                part = str(child).strip()
            elif isinstance(child, Tag) and child.name.lower() == "img":
                part = image_marker(child) or ""
            elif isinstance(child, Tag):
                part = child.get_text(" ", strip=True)
            else:
                part = ""
            if part:
                parts.append(part)
        if parts:
            append_line("\n".join(parts))
        else:
            append_break()

    def handle_node(node) -> None:
        if isinstance(node, NavigableString):
            append_line(str(node).replace("\xa0", " "))
            return
        if not isinstance(node, Tag):
            return

        name = node.name.lower()
        classes = " ".join(node.get("class") or [])
        if name in {"script", "style"} or "dccon" in classes or "zzbang" in classes:
            return
        if name == "img":
            if marker := image_marker(node):
                lines.append(marker)
        elif name == "br":
            append_break()
        elif name == "p":
            handle_paragraph(node)
        else:
            for child in node.children:
                handle_node(child)

    for child in write_div.children:
        handle_node(child)

    body_text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return body_text, images


def parse_dc_post(html: str, parts: DcUrlParts) -> DcPostData:
    """Parse DC post HTML into DcPostData."""
    soup = BeautifulSoup(html, "html.parser")

    title_el = soup.select_one("h3.title .title_subject")
    if not title_el:
        raise DcParseError("PARSE_NO_TITLE", "글 제목을 찾을 수 없습니다.")
    title = title_el.get_text(strip=True)

    write_div = soup.select_one(".write_div")
    if not write_div:
        raise DcParseError("PARSE_NO_BODY", "글 본문(.write_div)을 찾을 수 없습니다.")

    author = ""
    author_uid = None
    writer = soup.select_one(".gall_writer[data-uid], .gall_writer[data-nick]")
    if writer:
        author = writer.get("data-nick") or writer.get_text(strip=True)
        author_uid = (writer.get("data-uid") or "").strip() or None

    posted_at = ""
    date_el = soup.select_one(".gall_date")
    if date_el:
        posted_at = date_el.get_text(strip=True)

    page_title = soup.title.get_text(strip=True) if soup.title else title
    gallery_name = _extract_gallery_name(page_title, parts.gallery_id)

    body_text, images = _walk_write_div(write_div)
    attachments = _extract_attachments(soup)
    attachment_names = [name for _, name in attachments]
    match_attachment_filenames(images, attachments)

    if not body_text and not images:
        raise DcParseError("NO_CONTENT", "본문과 이미지를 모두 찾을 수 없습니다.")

    return DcPostData(
        source_url=parts.canonical_url,
        gallery_id=parts.gallery_id,
        gallery_type=parts.gallery_type,
        post_no=parts.post_no,
        title=title,
        gallery_name=gallery_name,
        author=author,
        posted_at=posted_at,
        body_text=body_text,
        author_uid=author_uid,
        images=images,
        attachments=attachment_names,
    )
