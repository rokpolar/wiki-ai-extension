"""HTTP-level guards: trusted-proxy client IP resolution and bounded/rate-limited upload streams."""
from __future__ import annotations

import hmac
import ipaddress
import re
import threading
from typing import Callable, Optional, Sequence
from urllib.parse import unquote

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from ..adapters.storage import RateLimiter
from ..config import IPNetwork, StudioSettings
from ..domain.wiki_titles import title_key

__all__ = ["CallerKeys", "UploadGuard", "_client_ip", "_is_trusted_proxy", "_read_bounded_body",
           "check_all_limits", "enforce_rate_limit", "parse_on_behalf", "token_matches"]

_ON_BEHALF_RE = re.compile(r"^[^\x00-\x1f\x7f-\x9f#<>\[\]|{}/]{1,80}$")

VALIDATE_PATH = "/api/studio/validate"
VALIDATE_RATE_LIMITED = dict(
    code="validate_rate_limited", message="검증 요청이 너무 많습니다. 잠시 후 다시 시도하세요.")
ANON_UPLOAD_RATE_LIMITED = dict(
    code="anon_upload_rate_limited",
    message="비로그인 제출 한도를 초과했습니다. 로그인하면 더 넉넉하게 업로드할 수 있습니다.")


_MULTI_CHECK_LOCK = threading.Lock()


def enforce_rate_limit(limiter: RateLimiter, key: str) -> None:
    retry = limiter.check(key)
    if retry is not None:
        raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})


def check_all_limits(limiters: Sequence[RateLimiter], key: str) -> Optional[int]:
    """Record a hit in every limiter, or in none of them when any is full; returns the longest wait."""
    with _MULTI_CHECK_LOCK:
        waits = [retry for limiter in limiters if (retry := limiter.peek(key)) is not None]
        if waits:
            return max(waits)
        waits = [retry for limiter in limiters if (retry := limiter.check(key)) is not None]
        return max(waits) if waits else None


def token_matches(secret: Optional[str], token: Optional[str]) -> bool:
    return bool(secret and token and hmac.compare_digest(secret.encode(), token.encode()))


def parse_on_behalf(raw: str) -> Optional[str]:
    """The wiki account in X-Studio-On-Behalf-Of as MediaWiki spells it; "" if absent, None if invalid."""
    name = unquote((raw or "").strip()).strip()
    if not name:
        return ""
    return title_key(name) or None if _ON_BEHALF_RE.fullmatch(name) else None


def _is_trusted_proxy(peer_host: str, networks: Sequence[IPNetwork] = ()) -> bool:
    try:
        ip = ipaddress.ip_address(peer_host)
        if ip.is_loopback:
            return True
        # Host-side nginx forwarding to a loopback-mapped Docker port arrives from bridge gateway (.1)
        if ip.version == 4 and ip in ipaddress.ip_network("172.16.0.0/12") and str(ip).endswith(".1"):
            return True
        return any(ip in network for network in networks)
    except ValueError:
        return False


def _client_ip(request: Request, networks: Sequence[IPNetwork] = ()) -> str:
    peer = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(peer, networks):
        forwarded = (request.headers.get("x-real-ip") or "").strip()
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return peer


class CallerKeys:
    """Which rate-limit bucket a request belongs to."""

    def __init__(self, settings: StudioSettings, client_ip: Optional[Callable[[Request], str]] = None):
        self._settings = settings
        self._networks = settings.trusted_proxies
        self._client_ip = client_ip

    def ip(self, request: Request) -> str:
        return self._client_ip(request) if self._client_ip else _client_ip(request, self._networks)

    def service_account(self, request: Request) -> Optional[str]:
        """The account a request with the genuine service token acts for.

        The account header alone proves nothing, and an admin token takes precedence over the service one.
        """
        headers = request.headers
        if headers.get("x-studio-admin-token") or not token_matches(
                self._settings.STUDIO_SERVICE_TOKEN, headers.get("x-studio-service-token")):
            return None
        return parse_on_behalf(headers.get("x-studio-on-behalf-of") or "") or None

    def bucket(self, request: Request) -> str:
        """Service requests all come from the MCP server's address, so they count per account instead."""
        account = self.service_account(request)
        return f"user:{account}" if account else self.ip(request)


async def _read_bounded_body(request: Request, max_bytes: int) -> bytes:
    """Read request body incrementally and abort with 413 as soon as max_bytes is exceeded."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise HTTPException(413, "payload too large")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(413, "payload too large")
        chunks.append(chunk)
    return b"".join(chunks)


class UploadGuard:
    """Rate limit before multipart parsing and bound the entire stream, including chunked uploads."""

    def __init__(self, app, limiter: RateLimiter, max_bytes: int, convert_max_bytes: Optional[int] = None,
                 validate_limiter: Optional[RateLimiter] = None,
                 bucket: Callable[[Request], str] = _client_ip):
        self.app = app
        self.bucket = bucket
        self.limiter = limiter
        # Dry runs must not use up the upload budget.
        self.limiters = {VALIDATE_PATH: validate_limiter or limiter}
        # multipart headers and metadata on top of the file budget
        self.limits = {
            "/api/studio/submissions": max_bytes + min(384 * 1024, max(128 * 1024, max_bytes)),
            VALIDATE_PATH: max_bytes + 128 * 1024,
            "/api/studio/convert": (convert_max_bytes or max_bytes) + 128 * 1024,
        }

    async def __call__(self, scope, receive, send):
        path = ""
        if scope["type"] == "http":
            path = scope["path"]
            root_path = (scope.get("root_path") or "").rstrip("/")
            if root_path and (path == root_path or path.startswith(root_path + "/")):
                path = path[len(root_path):]
            path = path.rstrip("/")
        if scope["type"] != "http" or scope["method"] != "POST" or path not in self.limits:
            return await self.app(scope, receive, send)
        request = Request(scope)
        retry = self.limiters.get(path, self.limiter).check(self.bucket(request))
        if retry is not None:
            detail = VALIDATE_RATE_LIMITED if path == VALIDATE_PATH else "too many requests"
            response = JSONResponse({"detail": detail}, status_code=429,
                                    headers={"Retry-After": str(retry)})
            return await response(scope, receive, send)
        remaining = self.limits[path]
        length = request.headers.get("content-length", "")
        if length.isdigit() and (len(length) > 20 or int(length) > remaining):
            response = JSONResponse({"detail": "GLB too large"}, status_code=413)
            return await response(scope, receive, send)

        async def bounded_receive():
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(413, "GLB too large")
            return message

        return await self.app(scope, bounded_receive, send)
