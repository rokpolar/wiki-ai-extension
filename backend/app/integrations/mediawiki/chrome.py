"""위키 Vector 헤더 — 위키 스킨의 상단 바 HTML을 가져와 AI Extension 화면 위에 그대로 쓴다.

브라우저의 위키 로그인 쿠키를 넘겨 받아오므로 사용자 메뉴도 위키와 같게 보인다.
HTML은 스크립트·이벤트 속성·javascript: URL을 지운 뒤에만 돌려준다.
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
# 대문과 일반 문서는 Next.js 읽기 화면이 맡으므로 MediaWiki가 그리는 빈 특수 문서에서 헤더를 읽는다.
HEADER_PAGE_PARAMS = {"title": "Special:BlankPage", "useskin": "vector-2022"}
_OWN_COOKIES = frozenset({"ai_extension_session"})
_URL_ATTRS = frozenset({"href", "src", "action", "xlink:href", "formaction"})
_DANGEROUS_TAGS = ["script", "iframe", "object", "embed", "style", "link", "meta", "base"]
# 위키 페이지 안에서 하나뿐인 id를 AI Extension 안에서 겹치지 않게 바꾼다
_ID_RENAMES = {
    "searchform": "ai-extension-wiki-searchform",
    "searchInput": "ai-extension-wiki-searchInput",
}


def wiki_public_origin() -> str:
    """브라우저가 접근하는 위키 주소 (끝 슬래시 없음)."""
    return (settings.MW_PUBLIC_URL or settings.MW_SITE_URL or "").strip().rstrip("/")


def wiki_style_href(origin: str) -> str:
    """Vector 헤더를 그리는 데 필요한 ResourceLoader CSS URL."""
    return f"{origin}/load.php?lang=ko&modules={WIKI_STYLE_MODULES}&only=styles&skin=vector-2022"


def wiki_session_cookies(cookies: Mapping[str, str]) -> dict[str, str]:
    """요청 쿠키 중 위키 세션에 해당하는 것만 고른다 (AI Extension 세션 쿠키 제외)."""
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
    """스크립트·임베드 태그, on* 이벤트 속성, javascript:/data: URL을 제거한다."""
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
    """MediaWiki 화면에서 Vector 헤더 컨테이너를 추출한다. 실패하면 빈 문자열."""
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
