"""Workspace links and browser authentication use the workspace origin at root."""

from http.cookies import SimpleCookie

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.plugin.draft_management import management_url
from tests.login_helpers import stub_login


@pytest.mark.parametrize(
    "url",
    [
        "https://workspace.test/prefix",
        "https://workspace.test?prefix=x",
        "https://workspace.test#prefix",
        "https://user:password@workspace.test",
        "ftp://workspace.test",
        "//workspace.test",
    ],
)
def test_workspace_setting_rejects_non_origin_urls(url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, WEB_PUBLIC_URL=url)


def test_workspace_defaults_to_wiki_origin_and_retires_prefix_setting():
    config = Settings(_env_file=None, MW_PUBLIC_URL="https://wiki.test/w/")
    assert config.web_public_url == "https://wiki.test"
    assert "AI_EXTENSION_BASE_PATH" not in Settings.model_fields


def test_draft_link_uses_workspace_origin_and_encodes_query(monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUBLIC_URL", "https://workspace.test")
    assert management_url("draft & 1", "approval/2") == (
        "https://workspace.test/mcp-drafts?draft_id=draft+%26+1&approval_request_id=approval%2F2"
    )


def test_workspace_origin_controls_login_csrf_and_root_cookies(client, monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUBLIC_URL", "https://workspace.test")
    client.base_url = "https://workspace.test"
    calls = stub_login(monkeypatch)
    response = client.get("/api/auth/csrf")
    cookie = SimpleCookie(response.headers["set-cookie"])["ai_extension_login"]
    assert cookie["path"] == "/" and cookie["secure"] and cookie["httponly"]
    token = response.json()["csrf_token"]
    body = {"username": "user", "password": "pw"}
    headers = {"X-CSRF-Token": token, "Sec-Fetch-Site": "same-origin"}
    rejected = client.post(
        "/api/auth/login", data=body, headers={**headers, "Origin": "https://wiki.test"}
    )
    assert rejected.status_code == 403 and not calls
    response = client.post(
        "/api/auth/login", data=body, headers={**headers, "Origin": "https://workspace.test"}
    )
    assert response.status_code == 200 and calls == [("user", "pw")]
    cookie = SimpleCookie(response.headers["set-cookie"])["ai_extension_session"]
    assert cookie["path"] == "/" and cookie["secure"] and cookie["httponly"]
    response = client.post("/api/auth/logout")
    assert SimpleCookie(response.headers["set-cookie"])["ai_extension_session"]["path"] == "/"
