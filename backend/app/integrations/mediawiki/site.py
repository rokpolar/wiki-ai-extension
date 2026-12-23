"""Cache read-only mwclient Site connections per process; open write connections with user
cookies.
"""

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
        # mwclient defaults (25 attempts, up to 30 seconds each) can block requests for minutes during outages.
        max_retries=2,
        retry_timeout=5,
        reqs={"timeout": 30},
    )


def readonly_site() -> mwclient.Site:
    """Cache an anonymous read-only Site to avoid repeated siteinfo initialization."""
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
    """Verify saved Wiki cookies remain logged in and return refreshed cookies."""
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
    """Open a Site with user Wiki cookies; raise WikiPermissionError without login/edit rights."""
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
    # mwclient refreshes logged_in from this response; a reused Site may have been logged out.
    if not site.logged_in:
        raise WikiPermissionError("위키 세션이 만료되었습니다. 다시 로그인하세요.")
    rights = result.get("query", {}).get("userinfo", {}).get("rights", [])
    if "edit" not in rights:
        raise WikiPermissionError(
            "위키 편집 권한이 없습니다. 편집 권한이 있는 계정으로 다시 로그인하세요."
        )
