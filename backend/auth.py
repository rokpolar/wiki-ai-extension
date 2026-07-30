"""
Wiki AI Extension 인증 모듈.
MediaWiki action=clientlogin 또는 브라우저 위키 세션 쿠키(SSO)로 인증하고,
Redis에 서버 사이드 세션을 30일 슬라이딩 TTL로 유지한다.
"""
import json
import secrets
import time
from typing import Optional
from urllib.parse import urlparse

import redis
import requests
from fastapi import Cookie, Depends, HTTPException, Response

from config import settings

SESSION_PREFIX = "ai_extension:session:"
SESSION_TTL = 30 * 24 * 3600  # 30일 (초)
COOKIE_NAME = "ai_extension_session"
LEGACY_COOKIE_NAME = "wiki_ai_extension_session"
PENDING_GROUP = "pending"
APPROVAL_EXEMPT_GROUPS = frozenset({"user", "sysop", "bureaucrat"})
QUEUE_ADMIN_GROUPS = frozenset({"sysop", "bureaucrat"})


def _r() -> redis.Redis:
    """세션 저장용 Redis 클라이언트를 반환한다."""
    return redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)


def wiki_api_url() -> str:
    """설정된 위키 사이트의 api.php URL을 만든다.

    위키에 $wgForceHTTPS=true 이면 HTTP 내부 URL로 받은 CSRF 토큰이 무효(badtoken)가 되므로,
    MW_SITE_URL이 http이고 MW_PUBLIC_URL이 https이면 공개 HTTPS URL을 사용한다.
    """
    site = (settings.MW_SITE_URL or "").strip()
    public = (settings.MW_PUBLIC_URL or "").strip()
    if site.startswith("http://") and public.startswith("https://"):
        parsed = urlparse(public)
    else:
        parsed = urlparse(site)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}/api.php"


def set_session_cookie(response: Response, sid: str) -> None:
    """응답에 ai_extension 세션 쿠키를 설정한다."""
    response.set_cookie(
        key=COOKIE_NAME,
        value=sid,
        max_age=SESSION_TTL,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path=settings.cookie_path,
    )


def clear_session_cookie(response: Response) -> None:
    """응답에서 세션 쿠키를 삭제한다."""
    response.delete_cookie(
        key=COOKIE_NAME,
        path=settings.cookie_path,
        samesite="lax",
    )


def fetch_wiki_user_groups(wiki_cookies: dict) -> list[str]:
    """위키 API로 로그인 사용자의 그룹 목록을 조회한다."""
    if settings.is_mediawiki_mock or not wiki_cookies:
        return ["user"]

    try:
        session = requests.Session()
        session.cookies.update(wiki_cookies)
        response = session.get(
            wiki_api_url(),
            params={
                "action": "query",
                "meta": "userinfo",
                "uiprop": "name|groups",
                "format": "json",
            },
            timeout=10,
        )
        response.raise_for_status()
        groups = response.json().get("query", {}).get("userinfo", {}).get("groups", [])
        return groups if isinstance(groups, list) else []
    except requests.RequestException:
        return []


def is_ai_extension_approved(
    username: str,
    groups: list[str] | None = None,
    wiki_cookies: dict | None = None,
) -> bool:
    """AI Extension 사용 승인 여부. pending 그룹은 차단, 운영자는 예외."""
    if settings.is_mediawiki_mock:
        return True
    if is_queue_admin(username, wiki_cookies=wiki_cookies):
        return True

    if groups is None:
        groups = fetch_wiki_user_groups(wiki_cookies or {})

    if any(group in APPROVAL_EXEMPT_GROUPS for group in groups):
        return True
    if PENDING_GROUP in groups:
        return False
    return True


def user_auth_info(username: str, wiki_cookies: dict | None = None) -> dict:
    """클라이언트에 반환할 인증 정보를 만든다."""
    cookies = wiki_cookies or {}
    return {
        "username": username,
        "is_queue_admin": is_queue_admin(username, wiki_cookies=cookies),
        "is_approved": is_ai_extension_approved(username, wiki_cookies=cookies),
    }


def browser_cookies_for_wiki(request_cookies: dict) -> dict:
    """브라우저가 보낸 쿠키 중 위키 세션 검증에 쓸 항목만 추출."""
    skip = {COOKIE_NAME, LEGACY_COOKIE_NAME}
    return {k: v for k, v in request_cookies.items() if k not in skip}


def resolve_session_id(
    ai_extension_session: Optional[str],
    wiki_ai_extension_session: Optional[str] = None,
) -> Optional[str]:
    """신·구 쿠키 이름에서 세션 ID를 선택한다."""
    return ai_extension_session or wiki_ai_extension_session


def resolve_wiki_session_from_browser(cookies: dict) -> Optional[tuple[str, dict]]:
    """브라우저 위키 쿠키로 로그인 사용자와 쿠키를 확인한다."""
    if settings.is_mediawiki_mock or not cookies:
        return None

    try:
        session = requests.Session()
        session.cookies.update(cookies)
        response = session.get(
            wiki_api_url(),
            params={
                "action": "query",
                "meta": "userinfo",
                "uiprop": "name|id",
                "format": "json",
            },
            timeout=10,
        )
        response.raise_for_status()
        userinfo = response.json().get("query", {}).get("userinfo", {})
        if userinfo.get("anon") or not userinfo.get("name"):
            return None

        wiki_cookies = requests.utils.dict_from_cookiejar(session.cookies)
        return userinfo["name"], wiki_cookies
    except requests.RequestException:
        return None


def bootstrap_session_from_wiki_cookies(
    request_cookies: dict,
    response: Response,
) -> Optional[dict]:
    """위키 로그인 쿠키가 유효하면 ai_extension_session을 발급."""
    wiki_cookies = browser_cookies_for_wiki(request_cookies)
    resolved = resolve_wiki_session_from_browser(wiki_cookies)
    if not resolved:
        return None

    username, validated_cookies = resolved
    sid = create_session(username, validated_cookies)
    set_session_cookie(response, sid)
    return {"username": username, "wiki_cookies": validated_cookies}


# ---------------------------------------------------------------------------
# Wiki clientlogin
# ---------------------------------------------------------------------------

def wiki_clientlogin(username: str, password: str) -> tuple[str, dict]:
    """위키 clientlogin API로 아이디·비밀번호 인증한다."""
    if not settings.MW_SITE_URL:
        raise ValueError("위키 URL(MW_SITE_URL)이 설정되지 않았습니다.")

    api_url = wiki_api_url()
    s = requests.Session()

    try:
        # 1단계: 로그인 토큰 발급
        r1 = s.get(
            api_url,
            params={"action": "query", "meta": "tokens", "type": "login", "format": "json"},
            timeout=10,
        )
        r1.raise_for_status()
        login_token = r1.json()["query"]["tokens"]["logintoken"]

        # 2단계: clientlogin
        r2 = s.post(
            api_url,
            data={
                "action": "clientlogin",
                "username": username,
                "password": password,
                "loginreturnurl": settings.MW_PUBLIC_URL or settings.MW_SITE_URL,
                "logintoken": login_token,
                "format": "json",
            },
            timeout=10,
        )
        r2.raise_for_status()

    except requests.RequestException as exc:
        raise ValueError(f"위키 서버에 연결할 수 없습니다: {exc}") from exc

    cl = r2.json().get("clientlogin", {})
    if cl.get("status") != "PASS":
        api_error = r2.json().get("error") or {}
        msg = (
            cl.get("message")
            or api_error.get("info")
            or cl.get("messagecode")
            or api_error.get("code")
            or "아이디 또는 비밀번호가 올바르지 않습니다."
        )
        raise ValueError(msg)

    wiki_username: str = cl.get("username", username)
    wiki_cookies: dict = requests.utils.dict_from_cookiejar(s.cookies)
    return wiki_username, wiki_cookies


# ---------------------------------------------------------------------------
# 세션 CRUD
# ---------------------------------------------------------------------------

def create_session(username: str, wiki_cookies: dict) -> str:
    """Redis에 세션을 저장하고 세션 ID 반환."""
    sid = secrets.token_urlsafe(32)
    payload = json.dumps(
        {
            "username": username,
            "wiki_cookies": wiki_cookies,
            "created_at": time.time(),
        }
    )
    _r().setex(f"{SESSION_PREFIX}{sid}", SESSION_TTL, payload)
    return sid


def get_session(sid: str) -> Optional[dict]:
    """Redis에서 세션 조회. 존재하면 슬라이딩 TTL 갱신 후 반환."""
    if not sid:
        return None
    key = f"{SESSION_PREFIX}{sid}"
    raw = _r().get(key)
    if not raw:
        return None
    _r().expire(key, SESSION_TTL)
    return json.loads(raw)


def delete_session(sid: str) -> None:
    """Redis에서 세션 레코드를 삭제한다."""
    _r().delete(f"{SESSION_PREFIX}{sid}")


def save_session(sid: str, session: dict) -> None:
    """Redis 세션 payload를 갱신한다."""
    payload = json.dumps(session)
    _r().setex(f"{SESSION_PREFIX}{sid}", SESSION_TTL, payload)


def maybe_refresh_wiki_cookies(sid: str, session: dict, request_cookies: dict) -> dict:
    """브라우저 위키 쿠키가 유효하고 같은 사용자면 세션 wiki_cookies만 갱신한다."""
    wiki_cookies = browser_cookies_for_wiki(request_cookies)
    resolved = resolve_wiki_session_from_browser(wiki_cookies)
    if not resolved:
        return session

    username, validated_cookies = resolved
    if username != session.get("username"):
        return session

    updated = {**session, "wiki_cookies": validated_cookies}
    save_session(sid, updated)
    return updated


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------

def is_queue_admin(username: str | None, wiki_cookies: dict | None = None) -> bool:
    """위키 사용자명이 실패 대기열·봇 초안 관리자인지 판단한다."""
    if not username:
        return False
    if username in settings.queue_admin_usernames:
        return True
    if wiki_cookies:
        groups = fetch_wiki_user_groups(wiki_cookies)
        if any(group in QUEUE_ADMIN_GROUPS for group in groups):
            return True
    return False


def require_session(
    ai_extension_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
    wiki_ai_extension_session: Optional[str] = Cookie(default=None, alias=LEGACY_COOKIE_NAME),
) -> dict:
    """유효한 로그인 세션이 없으면 401을 반환하는 FastAPI 의존성이다."""
    if settings.is_mediawiki_mock:
        return {"username": "MockUser", "wiki_cookies": {}}

    sid = resolve_session_id(ai_extension_session, wiki_ai_extension_session)
    if not sid:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    sess = get_session(sid)
    if not sess:
        raise HTTPException(status_code=401, detail="세션이 만료되었습니다. 다시 로그인하세요.")

    return sess


def require_approved_session(session: dict = Depends(require_session)) -> dict:
    """승인된 사용자만 통과시키는 FastAPI 의존성이다."""
    username = session.get("username", "")
    if not is_ai_extension_approved(username, wiki_cookies=session.get("wiki_cookies", {})):
        raise HTTPException(
            status_code=403,
            detail="계정 승인 대기 중입니다. 운영자 승인 후 AI Extension을 사용할 수 있습니다.",
        )
    return session


def require_queue_admin(session: dict = Depends(require_approved_session)) -> dict:
    """실패 대기열 관리 권한이 없으면 403을 반환하는 FastAPI 의존성이다."""
    if not is_queue_admin(session.get("username"), wiki_cookies=session.get("wiki_cookies")):
        raise HTTPException(status_code=403, detail="대기열 관리 권한이 없습니다.")
    return session
