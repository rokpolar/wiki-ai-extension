"""Shared login security test support."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

from starlette.testclient import TestClient

from app.core.config import settings


def oauth_transaction(client, *, name="Third Party", scopes="wiki:read"):
    callback = "https://other.test/callback"
    info = client.post(
        "/register",
        json={
            "redirect_uris": [callback],
            "client_name": name,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": scopes,
        },
    ).json()
    response = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": info["client_id"],
            "redirect_uri": callback,
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
            "state": "kept-state",
            "scope": scopes,
            "resource": settings.plugin_resource_url,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    return parse_qs(urlsplit(response.headers["location"]).query)["transaction"][0], info


def oauth_form(client, transaction):
    response = client.get("/oauth/wiki-login", params={"transaction": transaction})
    assert response.status_code == 200
    return {
        name: unescape(value)
        for name, value in re.findall(
            r'name="(transaction|csrf_token)" value="([^"]*)"', response.text
        )
    }


def open_oauth_client():
    from app.mcp_server.main import create_app

    with TestClient(create_app(), base_url=settings.plugin_public_url) as client:
        yield client
