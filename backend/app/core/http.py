"""Shared client addresses, response headers, request keys and health responses for the API
and MCP adapters.
"""

import logging
from functools import lru_cache
from ipaddress import ip_address, ip_network

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from app.core.config import settings
from app.core.hashing import sha256_text

logger = logging.getLogger("app")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def _ip(value):
    """Parse one address; an IPv4 peer on a dual-stack socket appears as ::ffff:a.b.c.d."""
    try:
        address = ip_address((value or "").strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


@lru_cache(maxsize=8)
def _networks(cidrs):
    return tuple(ip_network(entry.strip()) for entry in cidrs.split(",") if entry.strip())


_warned = False


def _warn_untrusted_proxy(peer):
    """Warn once: behind an unlisted proxy every visitor shares one address and rate limit."""
    global _warned
    if _warned:
        return
    _warned = True
    logger.warning(
        "신뢰하지 않는 피어 %s의 X-Real-IP를 무시했습니다. 프록시라면 TRUSTED_PROXY_CIDRS에 추가하세요.",
        peer,
    )


def is_trusted_proxy(peer):
    """Trust loopback and configured proxies only, never private address space as a whole."""
    address = _ip(peer)
    return address is not None and (
        address.is_loopback
        or any(address in network for network in _networks(settings.TRUSTED_PROXY_CIDRS))
    )


def client_ip_from(real_ip, client_host, *, empty_host_unknown=True):
    """Return X-Real-IP when a trusted proxy sent exactly one valid address, else the peer.

    Uvicorn may already have replaced the peer with the X-Forwarded-For client. That address is
    not a proxy, so it is returned as it is.
    """
    if forwarded := _ip(real_ip):
        if is_trusted_proxy(client_host):
            return str(forwarded)
        if forwarded != _ip(client_host):
            _warn_untrusted_proxy(client_host)
    return (client_host or "unknown") if empty_host_unknown else client_host


def client_ip(request):
    return client_ip_from(
        # Repeated headers join into an invalid address instead of silently picking one.
        ", ".join(request.headers.getlist("x-real-ip")),
        request.client.host if request.client else "unknown",
    )


class SecurityHeadersMiddleware:
    """Add default security headers when a response starts, without buffering its body.

    Headers a route already set, such as the login pages' Referrer-Policy, are kept.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


def csrf_key(prefix, *identities):
    return ":".join((prefix, *(sha256_text(value) for value in identities)))


def liveness():
    return {"alive": True}


def readiness_response(result):
    return JSONResponse(result, status_code=200 if result["ready"] else 503)
