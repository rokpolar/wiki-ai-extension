"""Fetch the Wiki Vector header for AI Extension. Forward browser Wiki cookies so user menus
match. Return HTML only after removing scripts, event attributes and javascript: URLs.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping

import requests
from bs4 import BeautifulSoup

from app.core.config import settings
from app.integrations.http import build_session

logger = logging.getLogger(__name__)

WIKI_STYLE_MODULES = (
    "ext.visualEditor.desktopArticleTarget.noscript|"
    "skins.vector.icons,styles|skins.vector.search.codex.styles|"
    "ext.sffwiki.notoSans"
)
FETCH_TIMEOUT_SEC = 10
# Read the header from an empty MediaWiki special page; Next.js serves the main and article pages.
HEADER_PAGE_PARAMS = {"title": "Special:BlankPage", "useskin": "vector-2022"}
_OWN_COOKIES = frozenset({"ai_extension_session"})
_URL_ATTRS = frozenset({"href", "src", "action", "xlink:href", "formaction"})
_DANGEROUS_TAGS = ["script", "iframe", "object", "embed", "style", "link", "meta", "base"]
# Rename Wiki IDs to avoid collisions inside AI Extension.
_ID_RENAMES = {
    "searchform": "ai-extension-wiki-searchform",
    "searchInput": "ai-extension-wiki-searchInput",
}


def wiki_public_origin() -> str:
    """Return the browser-facing Wiki origin without a trailing slash."""
    return (settings.MW_PUBLIC_URL or settings.MW_SITE_URL or "").strip().rstrip("/")


def wiki_style_href(origin: str) -> str:
    """Return ResourceLoader CSS needed to render the Vector header."""
    return f"{origin}/load.php?lang=ko&modules={WIKI_STYLE_MODULES}&only=styles&skin=vector-2022"


def wiki_session_cookies(cookies: Mapping[str, str]) -> dict[str, str]:
    """Select Wiki session cookies from the request, excluding the AI Extension session."""
    forwarded = {}
    for name, value in cookies.items():
        if name in _OWN_COOKIES or not value:
            continue
        lowered = name.lower()
        if (
            lowered.startswith(("sffwiki", "mw"))
            or "session" in lowered
            or lowered.endswith("token")
        ):
            forwarded[name] = value
    return forwarded


def sanitize_header_html(html: str) -> str:
    """Remove scripts/embedded tags, on* attributes and javascript:/data: URLs."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(_DANGEROUS_TAGS):
        tag.decompose()
    for tag in soup.find_all(True):
        for name, value in list(tag.attrs.items()):
            lowered = name.lower()
            if lowered.startswith("on"):
                del tag.attrs[name]
                continue
            if lowered not in _URL_ATTRS:
                continue
            text = (value if isinstance(value, str) else " ".join(value)).strip().lower()
            if text.startswith(("javascript:", "data:", "vbscript:")):
                del tag.attrs[name]
    return str(soup)


def fetch_wiki_header_html(cookies: Mapping[str, str]) -> str:
    """Extract the Vector header container from MediaWiki HTML; return an empty string on
    failure.
    """
    origin = wiki_public_origin()
    if not origin:
        return ""
    session = build_session()
    session.cookies.update(wiki_session_cookies(cookies))
    try:
        response = session.get(
            f"{origin}/index.php", params=HEADER_PAGE_PARAMS, timeout=FETCH_TIMEOUT_SEC
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("위키 헤더를 가져오지 못했습니다: %s", exc)
        return ""

    container = BeautifulSoup(response.text, "html.parser").select_one(".vector-header-container")
    if container is None:
        logger.warning("위키 화면에서 .vector-header-container를 찾지 못했습니다.")
        return ""
    html = str(container)
    for old, new in _ID_RENAMES.items():
        html = re.sub(rf'\bid="{old}"', f'id="{new}"', html, count=1)
    return sanitize_header_html(html)
