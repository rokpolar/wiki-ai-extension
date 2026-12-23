"""Pure SFFWiki title normalisation and page-URL building (no I/O)."""

from __future__ import annotations

import re
from urllib.parse import quote

DEFAULT_SITE_URL = "https://sffwiki.org"
# Control characters and those MediaWiki never allows in a title.
_ILLEGAL = re.compile(r"[\x00-\x1f\x7f-\x9f#\[\]{}<>|]")
_MAIN_PAGES = {"대문", "main page"}
_REVIEWS = "후기"

_BLOCKED = {
    'user', 'user talk', 'talk', 'file', 'file talk',
    'image', 'image talk', 'template', 'template talk', 'category',
    'category talk', 'special', 'mediawiki', 'mediawiki talk', 'help',
    'help talk', 'module', 'module talk', 'project', 'project talk',
    'media', 'sffwiki', 'sffwiki talk', 'timedtext', 'timedtext talk',
    'widget', 'widget talk', 'form', 'form talk', '사용자',
    '사용자토론', '사용자 토론', '토론', '파일', '파일토론',
    '파일 토론', '그림', '그림토론', '그림 토론', '틀',
    '틀토론', '틀 토론', '분류', '분류토론', '분류 토론',
    '특수', '특수기능', '미디어위키', '미디어위키토론', '미디어위키 토론',
    '도움말', '도움말토론', '도움말 토론', '모듈', '모듈토론',
    '모듈 토론', '프로젝트', '프로젝트토론', '프로젝트 토론', '미디어',
    '위키', '양식', '양식토론', '양식 토론',
}


def clean_title(title: str) -> str:
    if not isinstance(title, str) or not title.strip() or _ILLEGAL.search(title):
        raise ValueError("올바른 SFFWiki 문서 제목이 필요합니다.")
    normalized = " ".join(title.replace("_", " ").split())
    if not normalized or normalized.startswith(":"):
        raise ValueError("SFFWiki 일반 문서만 사용할 수 있습니다.")
    prefix, sep, _ = normalized.partition(":")
    if sep and prefix.strip().casefold() in _BLOCKED:
        raise ValueError("SFFWiki 일반 문서만 사용할 수 있습니다.")
    return title.strip()


def clean_product_title(title: str) -> str:
    """:func:`clean_title` for product documents only: no main page and no user reviews."""
    title = clean_title(title)
    parts = [" ".join(part.split()) for part in title.replace("_", " ").split("/")]
    if "/".join(parts).casefold() in _MAIN_PAGES or _REVIEWS in parts:
        raise ValueError("대문과 후기 문서는 제품 문서로 사용할 수 없습니다.")
    return title


def title_key(title: str) -> str:
    """Compare titles as MediaWiki does: underscores, spacing and first-letter case do not matter."""
    name = " ".join(title.replace("_", " ").split())
    return name[:1].upper() + name[1:]


def build_wiki_page_url(title: str, site: str = DEFAULT_SITE_URL) -> str:
    return site.rstrip("/") + "/index.php/" + quote(clean_title(title).replace(" ", "_"), safe=":")
