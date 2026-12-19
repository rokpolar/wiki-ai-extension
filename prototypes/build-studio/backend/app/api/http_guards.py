"""HTTP-level guards: trusted-proxy client IP resolution and bounded/rate-limited upload streams."""
from __future__ import annotations

import ipaddress
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from ..adapters.storage import RateLimiter

__all__ = ["UploadGuard", "_client_ip", "_is_trusted_proxy", "_read_bounded_body", "enforce_rate_limit"]


def enforce_rate_limit(limiter: RateLimiter, key: str) -> None:
    retry = limiter.check(key)
    if retry is not None:
        raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})


def _is_trusted_proxy(peer_host: str) -> bool:
    try:
        ip = ipaddress.ip_address(peer_host)
        if ip.is_loopback:
            return True
        # Host-side nginx forwarding to a loopback-mapped Docker port arrives from bridge gateway (.1)
        if ip.version == 4 and ip in ipaddress.ip_network("172.16.0.0/12") and str(ip).endswith(".1"):
            return True
    except ValueError:
        pass
    return False


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(peer):
        forwarded = (request.headers.get("x-real-ip") or "").strip()
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return peer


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

    def __init__(self, app, limiter: RateLimiter, max_bytes: int, convert_max_bytes: Optional[int] = None):
        self.app = app
        self.limiter = limiter
        # multipart headers and metadata on top of the file budget
        self.limits = {
            "/api/studio/submissions": max_bytes + min(384 * 1024, max(128 * 1024, max_bytes)),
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
        retry = self.limiter.check(_client_ip(request))
        if retry is not None:
            response = JSONResponse({"detail": "too many requests"}, status_code=429,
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
