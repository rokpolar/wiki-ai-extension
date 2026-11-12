"""DC gallery list and Gallog page parsers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.integrations.dcinside.client import GALLERY_BASE_URL
from app.integrations.dcinside.errors import DcParseError

_TOTAL_RE = re.compile(r"(?:게시글|posting)\s*\(\s*([\d,]+)\s*\)", re.IGNORECASE)
_PRIVATE_TEXT_RE = re.compile(
    r"(?:게시글|포스팅)[^.\n]{0,30}비공개|비공개[^.\n]{0,30}(?:게시글|포스팅)"
)
_PAGE_PARAM_RE = re.compile(r"[?&]page=(\d+)")

_GALLOG_ROW_SELECTOR = (
    ".cont_listbox li, .gallog_list li, ul.cont_list li, tr.ub-content, .posting_list li"
)
_GALLOG_FILTER_SELECTOR = (
    ".option_box li, .option_list li, .choice_box li, .gallog_option li, "
    "select[name='gallery'] option"
)
_PRIVATE_MARKER_SELECTOR = ".private, .private_txt, .secret, .no_access"
_CURRENT_PAGE_SELECTOR = ".page_num strong, .bottom_paging_box em, .paging strong"


@dataclass(frozen=True)
class GalleryPost:
    post_no: int
    title: str
    url: str
    author_uid: str | None
    posted_at: str | None = None
    subject: str | None = None


@dataclass(frozen=True)
class GallogPage:
    total_count: int | None
    gallery_names: tuple[str, ...]
    filter_names: tuple[str, ...]
    private: bool
    has_next: bool


def parse_gallery_list(html: str) -> list[GalleryPost]:
    """Extract ordinary posts from gallery HTML, excluding notices and advertisements."""
    rows = BeautifulSoup(html, "html.parser").select("tr.ub-content[data-no]")
    if not rows:
        raise DcParseError("SCHEMA", "갤러리 목록의 일반 글 행을 찾지 못했습니다.")

    posts: list[GalleryPost] = []
    for row in rows:
        raw_no = (row.get("data-no") or "").strip()
        number_cell = row.select_one(".gall_num")
        link = row.select_one(".gall_tit a[href*='no=']")
        if not raw_no.isdigit() or not link:
            continue
        if number_cell and not number_cell.get_text(strip=True).isdigit():
            continue
        title = link.get_text(" ", strip=True)
        if not title:
            continue
        writer = row.select_one(".gall_writer")
        uid = ((writer.get("data-uid") if writer else "") or "").strip() or None
        date_cell = row.select_one(".gall_date")
        subject_cell = row.select_one(".gall_subject")
        posts.append(
            GalleryPost(
                post_no=int(raw_no),
                title=title,
                url=urljoin(GALLERY_BASE_URL, link.get("href") or ""),
                author_uid=uid,
                posted_at=(
                    (date_cell.get("title") or date_cell.get_text(strip=True))
                    if date_cell
                    else None
                )
                or None,
                subject=subject_cell.get_text(strip=True) if subject_cell else None,
            )
        )
    if not posts:
        raise DcParseError("SCHEMA", "갤러리 목록에서 처리 가능한 일반 글을 찾지 못했습니다.")
    return posts


def _texts(soup: BeautifulSoup, selector: str) -> tuple[str, ...]:
    return tuple(
        text for element in soup.select(selector) if (text := element.get_text(" ", strip=True))
    )


def _has_next_page(soup: BeautifulSoup) -> bool:
    current = soup.select_one(_CURRENT_PAGE_SELECTOR)
    current_page = (
        int(current.get_text(strip=True))
        if current and current.get_text(strip=True).isdigit()
        else 1
    )
    pages = (
        int(match.group(1))
        for link in soup.select("a[href*='page=']")
        if (match := _PAGE_PARAM_RE.search(link.get("href") or ""))
    )
    return any(page > current_page for page in pages)


def parse_gallog_page(html: str) -> GallogPage:
    """Read Gallog totals, per-post gallery names, filters, privacy state and next-page links."""
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    total_match = _TOTAL_RE.search(text)
    total_count = int(total_match.group(1).replace(",", "")) if total_match else None

    rows = soup.select(_GALLOG_ROW_SELECTOR)
    gallery_names = _texts(soup, "span.gall_name, .gall_name")
    filter_names = _texts(soup, _GALLOG_FILTER_SELECTOR)

    private = bool(soup.select_one(_PRIVATE_MARKER_SELECTOR)) or bool(_PRIVATE_TEXT_RE.search(text))
    if total_count is not None and not gallery_names and "비공개" in text:
        private = True
    if private and not gallery_names:
        return GallogPage(total_count, (), filter_names, True, False)

    if total_count is None and not rows and not gallery_names:
        raise DcParseError(
            "SCHEMA", "갤로그의 총계, 게시글 행, 비공개 표식을 모두 찾지 못했습니다."
        )
    if total_count and not rows and not gallery_names:
        raise DcParseError("SCHEMA", "공개 갤로그 총계는 있지만 게시글 행이 없습니다.")
    return GallogPage(total_count, gallery_names, filter_names, False, _has_next_page(soup))
