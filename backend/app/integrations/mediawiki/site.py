"""mwclient Site 연결 — 읽기 전용 연결은 프로세스마다 재사용하고, 쓰기는 사용자 쿠키로 연다."""

from __future__ import annotations

import threading

import mwclient

from app.integrations.http import USER_AGENT
from app.integrations.mediawiki.api import WikiApi, is_logged_in
from app.integrations.mediawiki.errors import (
    WikiApiError,
    WikiPermissionError,
    WikiUnavailableError,
)
from app.integrations.mediawiki.urls import site_parts

_readonly_lock = threading.Lock()
_readonly_site: mwclient.Site | None = None
_readonly_key: tuple[str, str, str] | None = None


def _new_site(*, do_init: bool = True) -> mwclient.Site:
    scheme, host, path = site_parts()
    return mwclient.Site(
        host,
        path=path,
        scheme=scheme,
        clients_useragent=USER_AGENT,
        do_init=do_init,
        # mwclient 기본값(25회 × 최대 30초)은 위키 장애 시 요청을 수 분간 붙잡는다
        max_retries=2,
        retry_timeout=5,
        reqs={"timeout": 30},
    )


def readonly_site() -> mwclient.Site:
    """로그인 없는 읽기 전용 Site. siteinfo 초기화 비용을 아끼려고 캐시한다."""
    global _readonly_site, _readonly_key
    parts = site_parts()
    with _readonly_lock:
        if _readonly_site is None or _readonly_key != parts:
            _readonly_site = _new_site()
            _readonly_key = parts
        return _readonly_site


def reset_readonly_site() -> None:
    global _readonly_site, _readonly_key
    with _readonly_lock:
        _readonly_site = None
        _readonly_key = None


def refresh_wiki_cookies(wiki_cookies: dict) -> dict:
    """저장된 위키 쿠키가 아직 로그인 상태인지 확인하고, 갱신된 쿠키를 돌려준다."""
    api = WikiApi(cookies=wiki_cookies, timeout=10)
    try:
        userinfo = api.userinfo()
    except WikiUnavailableError:
        raise
    except WikiApiError as exc:
        raise WikiPermissionError(f"위키 세션을 확인하지 못했습니다: {exc}") from exc
    if not is_logged_in(userinfo):
        raise WikiPermissionError("위키 세션이 만료되었습니다. 다시 로그인하세요.")
    return api.cookies()


def user_site(wiki_cookies: dict) -> mwclient.Site:
    """사용자 위키 쿠키로 인증된 Site. 로그인·편집 권한이 없으면 WikiPermissionError."""
    cookies = refresh_wiki_cookies(wiki_cookies)
    site = _new_site(do_init=False)
    site.connection.cookies.update(cookies)
    site.site_init()
    assert_can_edit(site)
    return site


def assert_can_edit(site: mwclient.Site) -> None:
    if not site.logged_in:
        raise WikiPermissionError(
            "위키에 로그인되지 않았습니다. AI Extension에서 다시 로그인하세요."
        )
    result = site.get("query", meta="userinfo", uiprop="rights")
    rights = result.get("query", {}).get("userinfo", {}).get("rights", [])
    if "edit" not in rights:
        raise WikiPermissionError(
            "위키 편집 권한이 없습니다. 편집 권한이 있는 계정으로 다시 로그인하세요."
        )
