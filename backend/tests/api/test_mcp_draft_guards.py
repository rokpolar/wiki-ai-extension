"""Draft write guards: CSRF lifetime, account separation and the separate preview limit."""

import pytest

from app.api import mcp_drafts
from app.core.config import settings
from app.services.auth import COOKIE_NAME

HASH = "0" * 64
PREVIEW = {"expected_content_hash": HASH, "wikitext": "본문"}


@pytest.fixture
def drafts(monkeypatch, user_client):
    from tests.support.draft_publication import PRINCIPAL

    monkeypatch.setattr(mcp_drafts.principal, "resolve", lambda *args: PRINCIPAL)
    user_client.cookies.set(COOKIE_NAME, "session-a")
    return user_client


def _token(client):
    return client.get("/api/mcp-drafts/csrf").json()["csrf_token"]


def _headers(token):
    return {"Origin": "https://wiki.test", "X-CSRF-Token": token}


def test_csrf_read_keeps_the_value_and_restores_the_full_lifetime(drafts, fake_redis):
    token = _token(drafts)
    (key,) = fake_redis.keys("mcp:draft:csrf:*")
    fake_redis.expire(key, 2)
    assert _token(drafts) == token
    assert fake_redis.ttl(key) > 3000


def test_csrf_token_of_another_login_is_refused(drafts):
    token = _token(drafts)
    drafts.cookies.set(COOKIE_NAME, "session-b")
    assert _token(drafts) != token
    response = drafts.post("/api/mcp-drafts/none/render", json=PREVIEW, headers=_headers(token))
    assert (response.status_code, response.json()["code"]) == (403, "CSRF_INVALID")


def test_preview_and_document_actions_have_separate_limits(drafts, monkeypatch):
    monkeypatch.setattr(settings, "USER_JOB_RATE_LIMIT", 1)
    monkeypatch.setattr(settings, "PREVIEW_RATE_LIMIT", 3)
    headers = _headers(_token(drafts))
    edit = {**PREVIEW, "idempotency_key": "k"}

    def status(action, body):
        return drafts.post(f"/api/mcp-drafts/none/{action}", json=body, headers=headers).status_code

    assert [status("render", PREVIEW) for _ in range(4)] == [404, 404, 404, 429]
    assert [status("edit", edit) for _ in range(2)] == [404, 429]


@pytest.mark.parametrize(
    "changes",
    [
        {"Origin": "https://evil.test"},
        {"Origin": ""},
        {"Sec-Fetch-Site": "cross-site"},
        {"X-CSRF-Token": "비밀값".encode()},
        {"X-CSRF-Token": ""},
    ],
)
def test_preview_still_requires_origin_and_csrf(drafts, changes):
    response = drafts.post(
        "/api/mcp-drafts/none/render",
        json=PREVIEW,
        headers={**_headers(_token(drafts)), **changes},
    )
    assert response.status_code == 403


def test_empty_origin_is_refused_when_no_public_url_is_configured(drafts, monkeypatch):
    for name in ("WEB_PUBLIC_URL", "MW_PUBLIC_URL", "PLUGIN_PUBLIC_URL"):
        monkeypatch.setattr(settings, name, "")
    response = drafts.post(
        "/api/mcp-drafts/none/render",
        json=PREVIEW,
        headers={**_headers(_token(drafts)), "Origin": ""},
    )
    assert response.json()["code"] == "CSRF_ORIGIN_DENIED"
