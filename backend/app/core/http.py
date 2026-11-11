"""Shared request keys and health responses for API and MCP adapters."""

from starlette.responses import JSONResponse

from app.core.hashing import sha256_text


def client_ip_from(real_ip, client_host, *, empty_host_unknown=True):
    forwarded = real_ip.strip()
    if forwarded:
        return forwarded
    return (client_host or "unknown") if empty_host_unknown else client_host


def client_ip(request):
    return client_ip_from(
        request.headers.get("x-real-ip") or "",
        request.client.host if request.client else "unknown",
    )


def csrf_key(prefix, *identities):
    return ":".join((prefix, *(sha256_text(value) for value in identities)))


def liveness():
    return {"alive": True}


def readiness_response(result):
    return JSONResponse(result, status_code=200 if result["ready"] else 503)
