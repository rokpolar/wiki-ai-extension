"""Wiki administrators review the submission queue from their logged-in browser session."""

import pytest
from test_model_submissions import (ADMIN, API, BLOCKED, CARD, PENDING, QUEUE, SERVICE, auth_client, browser,
                                    fake_wiki_auth, settings, upload)

from app.wiki_auth import WikiAuthUnavailable, WikiUser

__all__ = ["fake_wiki_auth", "settings"]

SYSOP = WikiUser(True, "Boss", 1, ("*", "user", "sysop"))
BUREAUCRAT = WikiUser(True, "Chief", 2, ("*", "user", "bureaucrat"))
USERS = dict(
    sysop=SYSOP,
    bureaucrat=BUREAUCRAT,
    pending=PENDING,
    pending_sysop=WikiUser(True, "Soon", 3, ("*", "user", "sysop", "pending")),
    blocked=BLOCKED,
    blocked_sysop=WikiUser(True, "Fired", 4, ("*", "user", "sysop"), blocked=True),
    down=WikiAuthUnavailable("offline"),
)


@pytest.fixture
def studio(settings):
    client, _ = auth_client(settings, **USERS)
    with client:
        yield client


@pytest.fixture
def queued(studio):
    res = upload(studio, headers=browser("queue-session"))
    assert res.status_code == 201 and res.json()["status"] == "pending"
    return res.json()["id"]


def cookie(session):
    return {"Cookie": f"sffwiki_session={session}"}


@pytest.mark.parametrize("session, expected", [
    ("sysop", True), ("bureaucrat", True), ("member-session", False), ("pending", False),
    ("pending_sysop", False), ("blocked", False), ("blocked_sysop", False), ("down", False), (None, False),
])
def test_me_reports_admin(studio, session, expected):
    me = studio.get(API + "/me", headers=cookie(session) if session else {}).json()
    assert me["isAdmin"] is expected


@pytest.mark.parametrize("session", ["sysop", "bureaucrat"])
def test_admin_session_lists_every_status(studio, queued, session):
    for params in ({"status": "pending"}, {}):
        res = studio.get(QUEUE, params=params, headers=cookie(session))
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        assert [item["id"] for item in res.json()["items"]] == [queued]
    for status in ("rejected", "draft"):
        assert studio.get(QUEUE, params={"status": status}, headers=cookie(session)).json()["items"] == []


@pytest.mark.parametrize("session, status", [
    (None, 403), ("member-session", 403), ("pending", 403), ("pending_sysop", 403), ("blocked_sysop", 403),
    ("down", 503),
])
def test_others_cannot_review(studio, queued, session, status):
    headers = browser(session) if session else {k: v for k, v in browser().items() if k != "Cookie"}
    assert studio.get(QUEUE, params={"status": "pending"}, headers=headers).status_code == status
    # Without a status filter they still get the public list, even while the wiki is down.
    public = studio.get(QUEUE, headers=headers)
    assert public.status_code == 200 and public.json()["items"] == []
    for action in ("approve", "reject"):
        assert studio.post(f"{QUEUE}/{queued}/{action}", headers=headers).status_code == status
    assert studio.get(f"{QUEUE}/{queued}", headers=ADMIN).json()["status"] == "pending"


@pytest.mark.parametrize("action, status", [("approve", "approved"), ("reject", "rejected")])
def test_admin_session_reviews(studio, queued, action, status):
    res = studio.post(f"{QUEUE}/{queued}/{action}", headers=browser("sysop"), json={"reviewNote": "checked"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == status and res.json()["reviewNote"] == "checked"


def test_admin_session_reviews_without_a_configured_admin_token(studio, queued, settings):
    settings.STUDIO_ADMIN_TOKEN = None
    assert studio.post(f"{QUEUE}/{queued}/approve", headers=browser("member-session")).status_code == 503
    assert studio.post(f"{QUEUE}/{queued}/approve", headers=browser("sysop")).status_code == 200


@pytest.mark.parametrize("headers", [
    cookie("sysop"),
    browser("sysop", Origin="https://evil.example"),
    {**cookie("sysop"), "Origin": "http://localhost:5178"},
])
def test_admin_session_needs_csrf_proof(studio, queued, headers):
    for action in ("approve", "reject"):
        res = studio.post(f"{QUEUE}/{queued}/{action}", headers=headers)
        assert res.status_code == 403 and res.json()["detail"]["code"] == "csrf_failed"
    assert studio.get(f"{QUEUE}/{queued}", headers=ADMIN).json()["status"] == "pending"


def test_tokens_do_not_borrow_the_admin_session(studio, queued):
    """A wrong admin token or any Bearer token is judged by itself, not by the cookie next to it."""
    minted = studio.post(API + "/tokens", headers=browser("sysop"),
                         json={"name": "t", "scopes": ["models:read", "models:submit"]})
    assert minted.status_code == 201
    session = studio.post(API + "/upload-sessions", headers=browser("sysop"),
                          json={"wikiTitle": CARD, "category": "gpu"})
    assert session.status_code == 201, session.text
    bearers = [minted.json()["token"], session.json()["token"]]
    assert studio.get(API + "/me", headers={"Authorization": f"Bearer {bearers[0]}"}).json()["isAdmin"] is True
    for extra in ({"X-Studio-Admin-Token": "wrong"}, *({"Authorization": f"Bearer {raw}"} for raw in bearers), SERVICE):
        headers = browser("member-session" if extra is SERVICE else "sysop", **extra)
        assert studio.get(QUEUE, params={"status": "pending"}, headers=headers).status_code == 403
        assert studio.post(f"{QUEUE}/{queued}/approve", headers=headers).status_code == 403
