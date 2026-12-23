"""Trusted proxy addresses, default security headers and the public origin fallback."""

import asyncio

import pytest
from pydantic import ValidationError
from starlette.requests import Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core import http
from app.core.config import Settings, settings
from app.core.http import SecurityHeadersMiddleware, client_ip


def _request(peer, *real_ips):
    headers = [(b"x-real-ip", value.encode()) for value in real_ips]
    return Request({"type": "http", "headers": headers, "client": (peer, 1)})


@pytest.mark.parametrize(
    ("peer", "trusted"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("172.18.0.1", True),
        ("::ffff:172.18.0.1", True),
        ("10.9.4.4", True),
        ("172.18.0.2", False),
        ("172.17.0.1", False),
        ("192.168.0.1", False),
        ("10.10.0.1", False),
        ("203.0.113.5", False),
        ("testclient", False),
    ],
)
def test_real_ip_counts_only_from_loopback_or_a_listed_proxy(monkeypatch, peer, trusted):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_CIDRS", "172.18.0.1, 10.9.0.0/16")
    assert client_ip(_request(peer, "198.51.100.7")) == ("198.51.100.7" if trusted else peer)


def test_private_networks_are_not_trusted_by_default():
    assert Settings(_env_file=None).TRUSTED_PROXY_CIDRS == ""
    assert client_ip(_request("172.18.0.1", "198.51.100.7")) == "172.18.0.1"


@pytest.mark.parametrize(
    "values",
    [
        ("198.51.100.7, 198.51.100.8",),
        ("198.51.100.7", "198.51.100.8"),
        ("198.51.100.0/24",),
        ("unknown",),
        ("",),
        ("127.0.0.1:80",),
    ],
)
def test_anything_but_one_valid_address_falls_back_to_the_peer(values):
    assert client_ip(_request("127.0.0.1", *values)) == "127.0.0.1"


@pytest.mark.parametrize("value", ["172.18.0.1/16", "proxy.internal", "10.0.0.0/33"])
def test_invalid_proxy_setting_stops_startup(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, TRUSTED_PROXY_CIDRS=value)


def test_ignored_proxy_is_reported_once(monkeypatch, caplog):
    monkeypatch.setattr(http, "_warned", False)
    for peer in ("172.18.0.1", "172.18.0.1", "172.18.0.9"):
        client_ip(_request(peer, "198.51.100.7"))
    assert caplog.text.count("TRUSTED_PROXY_CIDRS") == 1
    assert "172.18.0.1" in caplog.text


@pytest.mark.parametrize(
    ("peer", "forwarded_for", "real_ip", "expected"),
    [
        # Uvicorn trusts loopback and replaces scope["client"] before the app sees it.
        ("127.0.0.1", "198.51.100.7", "198.51.100.7", "198.51.100.7"),
        ("127.0.0.1", "1.2.3.4, 198.51.100.7", "198.51.100.7", "198.51.100.7"),
        ("127.0.0.1", None, "198.51.100.7", "198.51.100.7"),
        # A direct visitor can send both headers, and neither is used.
        ("203.0.113.9", "198.51.100.7", "198.51.100.7", "203.0.113.9"),
    ],
)
def test_client_address_survives_uvicorn_proxy_headers(
    monkeypatch, caplog, peer, forwarded_for, real_ip, expected
):
    monkeypatch.setattr(http, "_warned", False)
    seen = []

    async def app(scope, receive, send):
        seen.append(client_ip(Request(scope)))

    headers = [(b"x-real-ip", real_ip.encode())]
    if forwarded_for:
        headers.append((b"x-forwarded-for", forwarded_for.encode()))
    scope = {"type": "http", "scheme": "http", "headers": headers, "client": (peer, 1)}
    asyncio.run(ProxyHeadersMiddleware(app)(scope, None, None))
    assert seen == [expected]
    # The rewritten peer is the visitor, not an unlisted proxy.
    assert ("TRUSTED_PROXY_CIDRS" in caplog.text) == (peer == "203.0.113.9")


def _start_headers(headers):
    sent = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    async def send(message):
        sent.append(message)

    asyncio.run(SecurityHeadersMiddleware(app)({"type": "http"}, None, send))
    return sent[0]["headers"]


def test_security_headers_are_defaults_and_keep_what_the_route_set():
    assert dict(_start_headers([])) == {
        b"x-content-type-options": b"nosniff",
        b"x-frame-options": b"DENY",
        b"referrer-policy": b"strict-origin-when-cross-origin",
    }
    kept = _start_headers([(b"referrer-policy", b"no-referrer"), (b"set-cookie", b"a=1")])
    policies = [value for name, value in kept if name == b"referrer-policy"]
    assert policies == [b"no-referrer"]
    assert (b"set-cookie", b"a=1") in kept


def test_workspace_responses_carry_security_headers(client):
    for path in ("/livez", "/api/auth/me?bootstrap=false", "/api/missing"):
        headers = client.get(path).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert client.get("/api/auth/csrf").headers.get_list("referrer-policy") == ["no-referrer"]


def test_mcp_responses_carry_security_headers(oauth_client):
    for path in ("/livez", "/mcp", "/.well-known/oauth-authorization-server"):
        headers = oauth_client.get(path).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize("url", ["", "wiki.example.org", "/w/"])
def test_missing_public_origin_is_empty_instead_of_a_bare_separator(url):
    config = Settings(_env_file=None, WEB_PUBLIC_URL="", MW_PUBLIC_URL=url, PLUGIN_PUBLIC_URL="")
    assert config.web_public_url == ""
    assert config.cookie_secure is False
