"""SFFWiki (MediaWiki) browser-session verification for Build Studio uploads.

The browser's MediaWiki session cookies are forwarded to the MediaWiki API
(`meta=userinfo`). Fail closed: if the wiki cannot be reached or answers with an
unexpected payload, `WikiAuthUnavailable` is raised and callers must reject the
request (503 `auth_unavailable`). Results are cached briefly per cookie hash.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast
from urllib.parse import urlsplit

import httpx

from ..config import StudioSettings
from ..domain.wiki_titles import DEFAULT_SITE_URL, clean_product_title, clean_title, title_key

_TIMEOUT_SEC = 5.0
_MAX_COOKIE_HEADER = 8192
_COOKIE_TOKEN = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,128}$")
_COOKIE_VALUE = re.compile(r"^[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]{1,1024}$")


class WikiAuthUnavailable(Exception):
    """The MediaWiki API could not verify the session (network error, timeout, bad payload)."""


ADMIN_GROUPS = frozenset({"sysop", "bureaucrat"})


@dataclass(frozen=True)
class WikiUser:
    authenticated: bool
    username: str = ""
    user_id: int | None = None
    groups: tuple[str, ...] = field(default_factory=tuple)
    blocked: bool = False

    @property
    def pending(self) -> bool:
        return "pending" in self.groups

    @property
    def can_upload(self) -> bool:
        return self.authenticated and not self.pending and not self.blocked

    @property
    def is_admin(self) -> bool:
        return self.can_upload and any(g in ADMIN_GROUPS for g in self.groups)


ANONYMOUS = WikiUser(authenticated=False)


def wiki_cookies(cookie_header: str) -> dict[str, str]:
    """Return only cookies that look like MediaWiki session/login cookies."""
    if not cookie_header or len(cookie_header) > _MAX_COOKIE_HEADER:
        return {}
    keep = ("_session", "UserID", "UserName", "Token")
    out: dict[str, str] = {}
    # Manual parse: SimpleCookie silently drops everything after one malformed cookie.
    for chunk in cookie_header.split(";"):
        name, sep, value = chunk.strip().partition("=")
        name, value = name.strip(), value.strip().strip('"')
        if sep and name.endswith(keep) and _COOKIE_TOKEN.fullmatch(name) and _COOKIE_VALUE.fullmatch(value):
            out[name] = value
    return out


def parse_userinfo(payload) -> WikiUser:
    """Interpret a `meta=userinfo` response (formatversion=2). Raise on unexpected shapes."""
    if not isinstance(payload, dict):
        raise WikiAuthUnavailable("invalid userinfo payload")
    info = (payload.get("query") or {}).get("userinfo") if isinstance(payload.get("query"), dict) else None
    if not isinstance(info, dict):
        raise WikiAuthUnavailable("userinfo missing")
    user_id = info.get("id")
    if info.get("anon") or not user_id:
        return ANONYMOUS
    name = info.get("name")
    if not isinstance(name, str) or not name.strip() or not isinstance(user_id, int):
        raise WikiAuthUnavailable("userinfo malformed")
    if not isinstance(info.get("groups"), list) or "user" not in info["groups"]:
        raise WikiAuthUnavailable("userinfo groups missing")
    groups = tuple(g for g in info.get("groups") or [] if isinstance(g, str))
    blocked = any(key in info for key in ("blockid", "blockedby", "blockreason", "blockexpiry"))
    return WikiUser(True, name.strip(), user_id, groups, blocked)


class WikiSessionAuth:
    """Resolve the SFFWiki user behind a browser Cookie header."""

    def __init__(
        self,
        settings: StudioSettings,
        http_get: Callable[[str, dict, dict], Any] | None = None,
        ttl_sec: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.settings = settings
        self._get = http_get or self._http_get
        self.ttl = ttl_sec
        self.clock = clock
        self._cache: dict[str, tuple[float, WikiUser]] = {}
        self._lock = threading.Lock()

    @property
    def api_url(self) -> str | None:
        return self.settings.SFFWIKI_AUTH_API_URL or self.settings.SFFWIKI_MEDIAWIKI_API_URL

    def _request_headers(self, url: str) -> dict[str, str]:
        return mediawiki_headers(self.settings, url)

    def _http_get(self, url: str, params: dict, cookies: dict):
        with httpx.Client(timeout=_TIMEOUT_SEC, follow_redirects=False) as client:
            response = client.get(url, params=params, cookies=cookies,
                                  headers=self._request_headers(url))
            response.raise_for_status()
            return response.json()

    def service_user(self, username: str) -> WikiUser:
        """Check the attributed account independently of the trusted service credential.

        The result carries the wiki's own spelling of the name, which ignores underscores and the
        case of the first letter only.
        """
        try:
            response = self._get(cast(str, self.api_url), {
                "action": "query", "list": "users", "ususers": username, "usprop": "groups|blockinfo",
                "format": "json", "formatversion": "2",
            }, {})
            info = response["query"]["users"][0]
            if title_key(info["name"]) != title_key(username):
                raise WikiAuthUnavailable("unexpected wiki user")
            return parse_userinfo({"query": {"userinfo": {**info, "id": info.get("userid")}}})
        except Exception as exc:
            raise WikiAuthUnavailable("wiki user lookup failed") from exc

    def is_cached(self, cookie_header: str) -> bool:
        """Return True if resolving this cookie header will NOT trigger an upstream MediaWiki call."""
        cookies = wiki_cookies(cookie_header or "")
        if not cookies:
            return True
        key = hashlib.sha256(
            "\n".join(f"{k}={v}" for k, v in sorted(cookies.items())).encode()
        ).hexdigest()
        now = self.clock()
        with self._lock:
            hit = self._cache.get(key)
            return bool(hit and hit[0] > now)

    def resolve(self, cookie_header: str) -> WikiUser:
        cookies = wiki_cookies(cookie_header or "")
        if not cookies:
            return ANONYMOUS
        url = self.api_url
        if not url:
            raise WikiAuthUnavailable("SFFWiki auth API not configured")
        key = hashlib.sha256(
            "\n".join(f"{k}={v}" for k, v in sorted(cookies.items())).encode()
        ).hexdigest()
        now = self.clock()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] > now:
                return hit[1]
        params = dict(action="query", meta="userinfo", uiprop="groups|blockinfo",
                      format="json", formatversion="2")
        try:
            user = parse_userinfo(self._get(url, params, cookies))
        except WikiAuthUnavailable:
            raise
        except Exception as exc:  # network errors, timeouts, HTTP errors, invalid JSON
            raise WikiAuthUnavailable(str(exc) or type(exc).__name__) from exc
        with self._lock:
            if len(self._cache) > 4096:
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            self._cache[key] = (now + self.ttl, user)
        return user


def mediawiki_headers(settings: StudioSettings, url: str) -> dict[str, str]:
    """Headers for MediaWiki API calls; an internal http:// API must see the public https host."""
    headers = {"User-Agent": "SFFWiki-BuildStudio/1.0"}
    target = urlsplit(url)
    site = urlsplit(site_url(settings))
    if target.scheme == "http" and site.scheme == "https" and site.netloc:
        headers["Host"] = site.netloc
        headers["X-Forwarded-Proto"] = "https"
    return headers


DRAFT_SUMMARY = "Build Studio 3D 모델 업로드 시 문서 자동 생성"


def draft_page_text(title: str) -> str:
    """Minimal placeholder article (no invented specs)."""
    return (
        f"'''{title}'''은(는) SFFWiki 3D Build Studio에 3D 모델이 등록된 제품 문서입니다.\n\n"
        "== 개요 ==\n"
        "<!-- 제품 사양과 설명을 채워 주세요. -->\n"
    )


class WikiEditFailed(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class WikiPageCreator:
    """Create a missing main-namespace article with the uploader's own MediaWiki session."""

    def __init__(self, settings: StudioSettings,
                 http: Callable[[str, str, dict, dict], Any] | None = None):
        self.settings = settings
        self._http = http or self._http_call

    @property
    def api_url(self) -> str | None:
        return self.settings.SFFWIKI_AUTH_API_URL or self.settings.SFFWIKI_MEDIAWIKI_API_URL

    def _http_call(self, method: str, url: str, params: dict, cookies: dict):
        with httpx.Client(timeout=_TIMEOUT_SEC, follow_redirects=False) as client:
            headers = mediawiki_headers(self.settings, url)
            if method == "POST":
                response = client.post(url, data=params, cookies=cookies, headers=headers)
            else:
                response = client.get(url, params=params, cookies=cookies, headers=headers)
            response.raise_for_status()
            # A token query may renew the wiki session before the edit request.
            cookies.update(response.cookies)
            return response.json()

    def create_if_missing(self, title: str, cookies: dict[str, str]) -> str:
        title = " ".join(clean_product_title(title).replace("_", " ").split())

        def same_title(value):
            try:
                canonical = " ".join(clean_title(value).replace("_", " ").split())
            except ValueError:
                return False
            return canonical in (title, title[:1].upper() + title[1:])

        url = self.api_url
        if not url:
            raise WikiEditFailed("wiki_unconfigured", "SFFWiki API not configured")
        if not cookies:
            raise WikiEditFailed("login_required")
        cookies = dict(cookies)
        base = {"format": "json", "formatversion": "2"}
        try:
            tokens = self._http("GET", url, {**base, "action": "query", "meta": "tokens", "type": "csrf"}, cookies)
            token = (((tokens or {}).get("query") or {}).get("tokens") or {}).get("csrftoken")
            if not token or token == "+\\":
                raise WikiEditFailed("login_required", "anonymous MediaWiki session")
            result = self._http("POST", url, {
                **base,
                "action": "edit",
                "title": title,
                "text": draft_page_text(title),
                "summary": DRAFT_SUMMARY,
                "createonly": "1",
                "token": token,
            }, cookies)
        except WikiEditFailed:
            raise
        except Exception as exc:
            raise WikiEditFailed("wiki_unavailable", str(exc) or type(exc).__name__) from exc
        error = (result or {}).get("error") if isinstance(result, dict) else None
        if isinstance(error, dict):
            if error.get("code") == "articleexists":
                try:
                    response = self._http("GET", url, {**base, "action": "query", "titles": title}, cookies)
                    page = response["query"]["pages"][0]
                    if page.get("ns") == 0 and page.get("pageid", 0) > 0 and same_title(page.get("title")):
                        return "exists"
                except Exception as exc:
                    raise WikiEditFailed("wiki_unavailable") from exc
                raise WikiEditFailed("edit_failed")
            raise WikiEditFailed(str(error.get("code") or "edit_failed"), str(error.get("info") or ""))
        edit = (result or {}).get("edit") if isinstance(result, dict) else None
        if not isinstance(edit, dict) or edit.get("result") != "Success" or not same_title(edit.get("title")):
            raise WikiEditFailed("edit_failed", "unexpected edit response")
        return "created"


def site_url(settings: StudioSettings) -> str:
    if settings.SFFWIKI_SITE_URL:
        return settings.SFFWIKI_SITE_URL.rstrip("/")
    return DEFAULT_SITE_URL


def login_url(settings: StudioSettings) -> str:
    return site_url(settings) + "/index.php?title=Special:UserLogin"


def signup_url(settings: StudioSettings) -> str:
    return site_url(settings) + "/index.php?title=Special:CreateAccount"


def origin_of(value: str) -> str | None:
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()
