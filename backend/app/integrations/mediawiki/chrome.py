"""Fetch the Wiki Vector header for AI Extension. Forward browser Wiki cookies so user menus
match. Return HTML only after removing scripts, event attributes and javascript: URLs.

The page is read from the server's wiki endpoint (site_parts, normally MW_SITE_URL) and shown
with links to the public wiki (MW_PUBLIC_URL). Browser cookies go to that endpoint only.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

from app.core.config import settings
from app.integrations.http import build_session
from app.integrations.mediawiki.errors import MediaWikiNotConfigured
from app.integrations.mediawiki.urls import site_parts

logger = logging.getLogger(__name__)

WIKI_STYLE_MODULES = (
    "ext.visualEditor.desktopArticleTarget.noscript|"
    "skins.vector.icons,styles|skins.vector.search.codex.styles|"
    "ext.sffwiki.notoSans"
)
FETCH_TIMEOUT_SEC = 10
# Read the header from an empty MediaWiki special page; Next.js serves the main and article pages.
HEADER_PAGE_PARAMS = {"title": "Special:BlankPage", "useskin": "vector-2022"}
# This app's own login, session and OAuth cookies. Two of them start with the wiki's prefix.
_OWN_COOKIES = frozenset(
    {
        "ai_extension_session",
        "ai_extension_login",
        "sffwiki_oauth_login",
        "sffwiki_oauth_session",
    }
)
_OWN_COOKIE_PREFIXES = ("ai_extension_", "sffwiki_oauth_")
_MAX_REDIRECTS = 3
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_DEFAULT_PORTS = {"http": 80, "https": 443}
# Browsers ignore these inside a URL scheme, so "java\tscript:" runs as javascript:.
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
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
    """Select Wiki session cookies from the request, excluding AI Extension and OAuth cookies."""
    forwarded = {}
    for name, value in cookies.items():
        lowered = name.lower()
        if not value or lowered in _OWN_COOKIES or lowered.startswith(_OWN_COOKIE_PREFIXES):
            continue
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
            text = value if isinstance(value, str) else " ".join(value)
            if (
                _CONTROL_CHARS.sub("", text)
                .strip()
                .lower()
                .startswith(("javascript:", "data:", "vbscript:"))
            ):
                del tag.attrs[name]
    return str(soup)


def _origin(url: str) -> tuple[str, str, int | None] | None:
    """(scheme, host, port) with the default port filled in; None when the URL has no host."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname:
        return None
    return parts.scheme, parts.hostname, port or _DEFAULT_PORTS.get(parts.scheme)


def _public_links(container, fetch_root: str, public_root: str) -> None:
    """Point absolute links at the server-side endpoint to the public wiki instead."""
    source, public = urlsplit(fetch_root), urlsplit(public_root)
    if _origin(fetch_root) == _origin(public_root):
        return
    source_path, public_path = source.path.rstrip("/") + "/", public.path.rstrip("/") + "/"
    for tag in container.find_all(True):
        for name in _URL_ATTRS & set(tag.attrs):
            value = tag.attrs[name]
            if not isinstance(value, str) or not re.match(r"(?:https?:)?//", value, re.I):
                continue
            target = urljoin(fetch_root, value)
            if _origin(target) != _origin(fetch_root):
                continue
            parts = urlsplit(target)
            path = parts.path or "/"
            if path.startswith(source_path):
                path = public_path + path[len(source_path) :]
            tag.attrs[name] = urlunsplit(
                parts._replace(scheme=public.scheme, netloc=public.netloc, path=path)
            )


def _get_header_page(session: requests.Session, url: str) -> requests.Response | None:
    """GET the header page, following redirects only within the origin that got the cookies."""
    params: dict | None = HEADER_PAGE_PARAMS
    for _ in range(_MAX_REDIRECTS + 1):
        response = session.get(url, params=params, timeout=FETCH_TIMEOUT_SEC, allow_redirects=False)
        if response.status_code not in _REDIRECT_STATUSES:
            response.raise_for_status()
            return response
        target = urljoin(url, response.headers.get("Location") or "")
        if _origin(target) != _origin(url):
            logger.warning("위키 헤더 요청이 다른 origin으로 넘겨져 중단했습니다.")
            return None
        url, params = target, None
    logger.warning("위키 헤더 요청의 리다이렉트가 너무 많습니다.")
    return None


def fetch_wiki_header_html(cookies: Mapping[str, str]) -> str:
    """Extract the Vector header container from MediaWiki HTML; return an empty string on
    failure.
    """
    try:
        scheme, host, path = site_parts()
    except MediaWikiNotConfigured:
        return ""
    fetch_root = f"{scheme}://{host}{path}"
    session = build_session()
    session.cookies.update(wiki_session_cookies(cookies))
    try:
        response = _get_header_page(session, f"{fetch_root}index.php")
    except requests.RequestException as exc:
        logger.warning("위키 헤더를 가져오지 못했습니다: %s", exc)
        return ""
    finally:
        session.close()
    if response is None:
        return ""

    container = BeautifulSoup(response.text, "html.parser").select_one(".vector-header-container")
    if container is None:
        logger.warning("위키 화면에서 .vector-header-container를 찾지 못했습니다.")
        return ""
    _public_links(container, fetch_root, wiki_public_origin())
    html = str(container)
    for old, new in _ID_RENAMES.items():
        html = re.sub(rf'\bid="{old}"', f'id="{new}"', html, count=1)
    return sanitize_header_html(html)
