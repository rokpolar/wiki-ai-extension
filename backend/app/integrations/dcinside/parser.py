import re

from bs4 import BeautifulSoup, NavigableString, Tag

from app.integrations.dcinside.errors import DcParseError
from app.integrations.dcinside.images import match_attachment_filenames, resolve_image_url
from app.integrations.dcinside.models import DcImage, DcPostData, DcUrlParts

DCCON_SRC_MARKERS = ("dccon.php", "dcimg.dcinside.com/dccon")
SKIP_IMG_ALT_PATTERN = re.compile(r"^\d{1,3}$")


def _extract_gallery_name(page_title: str, fallback_id: str) -> str:
    """HTML 페이지 제목에서 갤러리 표시 이름을 추출합니다."""
    if " - " in page_title:
        return page_title.rsplit(" - ", 1)[-1].strip()
    return fallback_id


def _clean_title(raw: str) -> str:
    """게시글 제목 문자열의 앞뒤 공백을 제거합니다."""
    return raw.strip()


def _is_dccon_image(img: Tag) -> bool:
    """이미지 태그가 디시콘·로딩 플레이스홀더인지 판별합니다."""
    src = (img.get("src") or "").lower()
    if any(marker in src for marker in DCCON_SRC_MARKERS):
        return True
    alt = (img.get("alt") or "").strip()
    if SKIP_IMG_ALT_PATTERN.match(alt):
        return True
    return False


def _extract_attachments(soup: BeautifulSoup) -> list[tuple[str, str]]:
    """HTML에서 첨부파일 다운로드 URL과 파일명 목록을 추출합니다."""
    attachments: list[tuple[str, str]] = []
    for link in soup.select(".appending_file a[href]"):
        href = link.get("href") or ""
        filename = link.get_text(strip=True)
        if "download.php" in href and filename:
            attachments.append((href, filename))
    return attachments


def _walk_write_div(write_div: Tag) -> tuple[str, list[DcImage]]:
    """write_div DOM을 순회해 본문 텍스트와 이미지 목록을 만듭니다."""
    lines: list[str] = []
    images: list[DcImage] = []
    image_order = 0

    def append_line(text: str) -> None:
        """중복 없이 본문 줄 목록에 텍스트 한 줄을 추가합니다."""
        text = text.strip()
        if not text:
            return
        if lines and lines[-1] == text:
            return
        lines.append(text)

    def handle_node(node) -> None:
        """DOM 노드 하나를 처리해 텍스트·이미지 플레이스홀더를 반영합니다."""
        nonlocal image_order

        if isinstance(node, NavigableString):
            text = str(node).replace("\xa0", " ")
            if text.strip():
                append_line(text.strip())
            return

        if not isinstance(node, Tag):
            return

        name = node.name.lower()
        if name in {"script", "style"}:
            return

        classes = " ".join(node.get("class") or [])
        if "dccon" in classes or "zzbang" in classes:
            return

        if name == "img":
            if _is_dccon_image(node):
                return
            url = resolve_image_url(node.get("src"), node.get("data-original"))
            if url:
                images.append(
                    DcImage(
                        url=url,
                        order=image_order,
                        alt=node.get("alt"),
                    )
                )
                lines.append(f"[IMAGE:{image_order}]")
                image_order += 1
            return

        if name == "br":
            if lines and lines[-1] != "":
                lines.append("")
            return

        if name == "p":
            block_parts: list[str] = []
            for child in node.children:
                if isinstance(child, NavigableString):
                    part = str(child).strip()
                    if part:
                        block_parts.append(part)
                elif isinstance(child, Tag) and child.name.lower() == "img":
                    if not _is_dccon_image(child):
                        url = resolve_image_url(child.get("src"), child.get("data-original"))
                        if url:
                            images.append(
                                DcImage(
                                    url=url,
                                    order=image_order,
                                    alt=child.get("alt"),
                                )
                            )
                            block_parts.append(f"[IMAGE:{image_order}]")
                            image_order += 1
                elif isinstance(child, Tag):
                    inner = child.get_text(" ", strip=True)
                    if inner:
                        block_parts.append(inner)
            if block_parts:
                append_line("\n".join(block_parts))
            else:
                if lines and lines[-1] != "":
                    lines.append("")
            return

        for child in node.children:
            handle_node(child)

    for child in write_div.children:
        handle_node(child)

    body_text = "\n".join(lines)
    body_text = re.sub(r"\n{3,}", "\n\n", body_text).strip()
    return body_text, images


def parse_dc_post(html: str, parts: DcUrlParts) -> DcPostData:
    """디시 글 HTML을 파싱해 DcPostData 구조로 변환합니다."""
    soup = BeautifulSoup(html, "html.parser")

    title_el = soup.select_one("h3.title .title_subject")
    if not title_el:
        raise DcParseError("PARSE_NO_TITLE", "글 제목을 찾을 수 없습니다.")
    title = _clean_title(title_el.get_text(strip=True))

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
