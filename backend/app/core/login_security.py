"""Small, bounded login forms and browser-bound pre-login CSRF tokens."""

from __future__ import annotations

import secrets
from typing import cast
from urllib.parse import parse_qsl, urlsplit

from starlette.datastructures import FormData, UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import settings
from app.core.errors import ApiError
from app.core.http import csrf_key
from app.core.redis import get_redis

LOGIN_MAX_BODY_BYTES = 16 * 1024
LOGIN_MAX_FIELDS = 8
LOGIN_MAX_USERNAME_BYTES = 256
LOGIN_MAX_PASSWORD_BYTES = 4096
LOGIN_MAX_IDENTITY_BYTES = 512
CSRF_TTL_SEC = 600
LOGIN_RESPONSE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
OAUTH_LOGIN_FORM_HEADERS = {**LOGIN_RESPONSE_HEADERS, "Referrer-Policy": "strict-origin"}


def require_login_origin(request: Request, *, oauth: bool = False) -> None:
    public_url = settings.plugin_public_url if oauth else settings.web_public_url
    url = urlsplit(public_url)
    expected = f"{url.scheme}://{url.netloc}"
    if request.headers.get("origin") != expected or request.headers.get("sec-fetch-site") not in (
        None,
        "same-origin",
        "none",
    ):
        raise ApiError(403, "CSRF_ORIGIN_DENIED", "같은 SFFWiki 화면에서 로그인해 주세요.")


def _cookie_name(oauth: bool) -> str:
    return "sffwiki_oauth_login" if oauth else "ai_extension_login"


def _csrf_key(browser: str, oauth: bool, transaction: str = "") -> str:
    return csrf_key(f"login:csrf:{'oauth' if oauth else 'web'}", browser, transaction)


def issue_login_csrf(
    request: Request, response: Response, *, oauth: bool = False, transaction: str = ""
) -> str | None:
    browser = request.cookies.get(_cookie_name(oauth), "")
    if not browser or len(browser) > 100:
        browser = secrets.token_urlsafe(32)
    client = get_redis()
    key = _csrf_key(browser, oauth, transaction)
    client.set(key, secrets.token_urlsafe(32), nx=True, ex=CSRF_TTL_SEC)
    token = cast(str | bytes | None, client.get(key))
    # GET does not authenticate the browser, and its token must never be cached.
    response.headers.update(LOGIN_RESPONSE_HEADERS)
    response.set_cookie(
        _cookie_name(oauth),
        browser,
        max_age=CSRF_TTL_SEC,
        httponly=True,
        secure=settings.plugin_public_url.startswith("https://")
        if oauth
        else settings.cookie_secure,
        samesite="lax",
        path="/oauth" if oauth else "/",
    )
    return token.decode() if isinstance(token, bytes) else token


def require_login_csrf(
    request: Request, token: str, *, oauth: bool = False, transaction: str = ""
) -> None:
    browser = request.cookies.get(_cookie_name(oauth), "")
    known = cast(
        str | bytes | None,
        (
            get_redis().get(_csrf_key(browser, oauth, transaction))
            if browser and len(browser) <= 100
            else None
        ),
    )
    if isinstance(known, bytes):
        known = known.decode()
    if not known or not token or not secrets.compare_digest(token.encode(), known.encode()):
        raise ApiError(403, "CSRF_INVALID", "로그인 화면을 새로고침한 뒤 다시 실행하세요.")


def clear_login_csrf(request: Request, *, oauth: bool = False, transaction: str = "") -> None:
    """Consume only the completed login's token; keep retries and other tabs intact."""
    browser = request.cookies.get(_cookie_name(oauth), "")
    if browser and len(browser) <= 100:
        get_redis().delete(_csrf_key(browser, oauth, transaction))


async def bounded_login_form(request: Request) -> FormData:
    """Bound actual streamed bytes before invoking either form parser (ignore claimed size)."""
    length = request.headers.get("content-length")
    if length:
        try:
            if int(length) < 0:
                raise ValueError
            if int(length) > LOGIN_MAX_BODY_BYTES:
                raise HTTPException(413, "로그인 입력이 너무 큽니다.")
        except ValueError as exc:
            raise HTTPException(400, "잘못된 Content-Length입니다.") from exc
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > LOGIN_MAX_BODY_BYTES:
            raise HTTPException(413, "로그인 입력이 너무 큽니다.")
        body.extend(chunk)
    request._body = bytes(body)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type == "application/x-www-form-urlencoded":
        try:
            pairs = parse_qsl(
                body.decode("utf-8"), keep_blank_values=True, max_num_fields=LOGIN_MAX_FIELDS
            )
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(400, "잘못된 로그인 입력입니다.") from exc
        form = FormData(cast(list[tuple[str, str | UploadFile]], pairs))
    elif content_type == "multipart/form-data":
        form = await request.form(
            max_files=0, max_fields=LOGIN_MAX_FIELDS, max_part_size=LOGIN_MAX_BODY_BYTES
        )
    else:
        raise HTTPException(400, "폼 형식으로 로그인해 주세요.")
    if len(form.multi_items()) != len(form):
        raise HTTPException(400, "중복 로그인 필드는 허용되지 않습니다.")
    for name, value in form.multi_items():
        limit = {
            "username": LOGIN_MAX_USERNAME_BYTES,
            "password": LOGIN_MAX_PASSWORD_BYTES,
        }.get(name, LOGIN_MAX_IDENTITY_BYTES)
        if (
            not isinstance(value, str)
            or len(name.encode("utf-8")) > LOGIN_MAX_IDENTITY_BYTES
            or len(value.encode("utf-8")) > limit
        ):
            raise HTTPException(400, "로그인 필드가 너무 큽니다.")
    return form
