"""Logged-out browser uploads: review queue only, behind per-IP and global caps."""
# ruff: noqa: F401, F811  (pytest fixtures imported from test_studio_tokens)

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.adapters.sffwiki_adapter import SffwikiAdapter
from app.adapters.storage import RateLimiter
from app.adapters.wiki_auth import WikiAuthUnavailable
from app.adapters.wiki_verifier import WikiPageVerifier
from app.api.http_guards import check_all_limits
from app.api.main import create_app
from app.services.submission_services import SubmissionServices
from test_model_submissions import (
    ADMIN,
    API,
    BROWSER,
    CARD,
    MEMBER,
    QUEUE,
    QUEUE_USER,
    FakeWikiAuth,
    FakeWikiEditor,
    browser,
    pack,
    scene,
    upload,
)
from test_studio_tokens import ALICE, BLOCKED_ALICE, assert_error, convert, settings

LOGGED_OUT = {k: v for k, v in BROWSER.items() if k != "Cookie"}
NEW_COOLER = "Brand New Cooler"


class DownWikiAuth(FakeWikiAuth):
    """The wiki auth API is unreachable for every lookup."""

    def resolve(self, cookie_header):
        raise WikiAuthUnavailable("timeout")


def make_client(settings, *, auth=None, editor=None, hour=None, day=None):
    auth = auth or FakeWikiAuth(users={"member-session": MEMBER, "queue-session": QUEUE_USER,
                                       "alice": ALICE, "blocked": BLOCKED_ALICE})
    editor = editor or FakeWikiEditor()
    adapter = SffwikiAdapter(settings)
    offline = WikiPageVerifier(settings, adapter)
    settings.SFFWIKI_MEDIAWIKI_API_URL = "https://sffwiki.org/api.php"

    def get(url):
        params = parse_qs(urlsplit(url).query)
        if params["action"] == ["opensearch"]:
            return ["", [], [], []]
        record = offline.verify_page(params["titles"][0])
        page = {"ns": 0, "title": record.wikiTitle, "pageid": 1} if record.exists else {
            "ns": 0, "title": params["titles"][0], "missing": True}
        return {"query": {"pages": [page]}}

    app = create_app(settings, adapter=adapter, wiki_verifier=WikiPageVerifier(settings, adapter, get),
                     wiki_auth=auth, wiki_editor=editor, anon_hour_limiter=hour, anon_day_limiter=day)
    # A loopback peer is a trusted proxy, so X-Real-IP picks the client address.
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.editor = editor
    return client


@pytest.fixture
def anon(settings):
    with make_client(settings) as client:
        yield client


def anon_upload(client, n=0, ip="203.0.113.1", headers=None, **fields):
    """Each call uploads distinct bytes so the duplicate-pending check never fires."""
    return upload(client, data=pack(scene()) + b"\0" * (4 * n), headers={**LOGGED_OUT, "X-Real-IP": ip,
                                                                          **(headers or {})}, **fields)


# --- what a logged-out browser may do ---------------------------------------------------------


def test_logged_out_upload_goes_to_the_review_queue(anon):
    res = anon_upload(anon)
    assert res.status_code == 201, res.text
    sub = res.json()
    assert sub["status"] == "pending" and sub["verifiedAuthor"] is False and sub["wikiUserId"] is None
    assert sub["author"] == "anonymous" and sub["sourceChannel"] == "web_upload"
    assert anon.get(QUEUE).json()["total"] == 0  # public list is approved-only
    assert anon.get(QUEUE, params={"status": "pending"}, headers=ADMIN).json()["total"] == 1
    assert all(p.get("glbUrl") is None or sub["id"] not in p["glbUrl"]
               for p in anon.get(API + "/catalog").json()["parts"])


def test_logged_out_upload_may_name_a_missing_page(anon):
    res = upload(anon, NEW_COOLER, "cooler", headers={**LOGGED_OUT, "X-Real-IP": "203.0.113.1"})
    assert res.status_code == 201, res.text
    assert res.json()["status"] == "pending" and res.json()["wikiPageMissing"] is True
    assert anon.editor.created == []


def test_logged_out_upload_is_never_published(anon):
    res = anon_upload(anon, autoApprove="true")
    assert res.status_code == 403 and res.json()["detail"] == "invalid admin token"
    assert anon.get(QUEUE, params={"status": "pending"}, headers=ADMIN).json()["total"] == 0


def test_logged_out_upload_cannot_be_a_draft(anon):
    assert_error(anon_upload(anon, draft="true"), 401, "login_required")
    assert anon.get(QUEUE, params={"status": "draft"}, headers=ADMIN).json()["total"] == 0


def test_claimed_author_name_grants_no_ownership(anon):
    sub = anon_upload(anon, author="Alice").json()
    assert sub["author"] == "Alice" and sub["verifiedAuthor"] is False
    mine = anon.get(QUEUE + "/mine", headers={"Cookie": "sffwiki_session=alice"})
    assert mine.status_code == 200 and mine.json()["total"] == 0
    assert anon.get(f"{QUEUE}/{sub['id']}", headers={"Cookie": "sffwiki_session=alice"}).status_code in (401, 403, 404)


# --- what still fails closed ------------------------------------------------------------------


@pytest.mark.parametrize("override", [{"Origin": "https://evil.example"}, {"X-Studio-Client": "bot"}])
def test_logged_out_upload_requires_csrf(anon, override):
    assert_error(anon_upload(anon, headers=override), 403, "csrf_failed")


@pytest.mark.parametrize("value", ["Bearer nonsense", "Bearer", "Bearer sff_pat_" + "x" * 43])
def test_bad_bearer_is_never_downgraded_to_anonymous(anon, value):
    assert_error(anon_upload(anon, headers={"Authorization": value}), 401, "invalid_token")


def test_blocked_account_stays_blocked(anon):
    res = upload(anon, headers={**browser("blocked"), "X-Real-IP": "203.0.113.1"})
    assert_error(res, 403, "account_blocked")


def test_wiki_outage_only_lets_cookieless_requests_through(settings):
    with make_client(settings, auth=DownWikiAuth()) as client:
        assert_error(upload(client, headers={**browser("alice"), "X-Real-IP": "203.0.113.1"}),
                     503, "auth_unavailable")
        res = anon_upload(client)
        assert res.status_code == 201, res.text
        assert res.json()["status"] == "pending" and res.json()["verifiedAuthor"] is False


def test_disabled_anonymous_uploads_require_login(anon, settings):
    settings.STUDIO_ALLOW_ANON_SUBMISSIONS = False
    assert_error(anon_upload(anon), 401, "login_required")
    me = anon.get(API + "/me").json()
    assert me["canUpload"] is False and me["anonymousUploadAllowed"] is False and me["reason"] == "login_required"


def test_other_routes_stay_login_only(anon):
    headers = {**LOGGED_OUT, "X-Real-IP": "203.0.113.1"}
    assert_error(convert(anon, headers), 401, "login_required")
    assert_error(anon.post(API + "/validate", headers=headers, data={"category": "gpu"},
                           files={"file": ("card.glb", pack(scene()), "model/gltf-binary")}),
                 401, "login_required")
    assert_error(anon.post(API + "/tokens", headers=headers, json={"name": "CI", "scopes": ["models:read"]}),
                 401, "login_required")
    assert_error(anon.get(API + "/tokens", headers=headers), 401, "login_required")
    assert_error(anon.delete(API + "/tokens/abc", headers=headers), 401, "login_required")
    assert_error(anon.post(API + "/upload-sessions", headers=headers, json={"wikiTitle": CARD, "category": "gpu"}),
                 401, "login_required")
    assert_error(anon.get(QUEUE + "/mine", headers=headers), 401, "login_required")
    assert_error(anon.post(QUEUE + "/abcdefgh1234/publish", headers=headers), 401, "login_required")
    assert_error(anon.delete(QUEUE + "/abcdefgh1234", headers=headers), 401, "login_required")
    assert_error(anon.post(API + "/models/some-part/rollback", headers=headers, json={"targetRevision": 1}),
                 401, "login_required")
    for res in (anon.post(API + "/render", headers=headers, json={}),
                anon.get(API + "/render/abcdefgh1234", headers=headers),
                anon.post(API + "/render/abcdefgh1234/register", headers=headers)):
        assert res.status_code in (403, 422) and res.status_code != 200


# --- rate limits and queue cap ----------------------------------------------------------------


def test_hourly_ip_limit(settings):
    with make_client(settings, hour=RateLimiter(3, window_sec=3600.0)) as client:
        assert [anon_upload(client, n).status_code for n in range(3)] == [201, 201, 201]
        limited = anon_upload(client, 3)
        detail = assert_error(limited, 429, "anon_upload_rate_limited")
        assert detail["message"] == "비로그인 제출 한도를 초과했습니다. 로그인하면 더 넉넉하게 업로드할 수 있습니다."
        assert 60 < int(limited.headers["retry-after"]) <= 3601
        assert anon_upload(client, 4, ip="203.0.113.2").status_code == 201  # per IP
        member = upload(client, data=pack(scene()) + b"\0" * 64, headers={**browser("member-session"),
                                                                           "X-Real-IP": "203.0.113.1"})
        assert member.status_code == 201  # logged-in users are not counted


def test_daily_ip_limit(settings):
    hour, day = RateLimiter(10, window_sec=3600.0), RateLimiter(4, window_sec=86400.0)
    with make_client(settings, hour=hour, day=day) as client:
        assert [anon_upload(client, n).status_code for n in range(4)] == [201] * 4
        limited = anon_upload(client, 4)
        assert_error(limited, 429, "anon_upload_rate_limited")
        assert int(limited.headers["retry-after"]) > 3600


def test_a_full_bucket_does_not_use_up_the_other():
    now = [0.0]
    hour = RateLimiter(2, clock=lambda: now[0], window_sec=3600.0)
    day = RateLimiter(3, clock=lambda: now[0], window_sec=86400.0)
    assert [check_all_limits([hour, day], "k") for _ in range(2)] == [None, None]
    for _ in range(5):
        assert check_all_limits([hour, day], "k") is not None  # hour is full: day must stay at 2
    now[0] = 3601.0
    assert check_all_limits([hour, day], "k") is None  # third and last daily slot
    assert check_all_limits([hour, day], "k") > 3600


def test_rate_limiter_window_is_backward_compatible():
    now = [0.0]
    limiter = RateLimiter(1, clock=lambda: now[0])
    assert limiter.window == 60.0 and limiter.check("a") is None and limiter.check("a") == 61
    assert limiter.peek("a") == 61 and limiter.peek("unseen") is None
    now[0] = 60.0
    assert limiter.peek("a") is None and limiter.check("a") is None


def test_global_anonymous_queue_cap(settings):
    settings.STUDIO_ANON_MAX_PENDING_TOTAL = 2
    with make_client(settings) as client:
        assert anon_upload(client, 0, ip="203.0.113.1").status_code == 201
        assert anon_upload(client, 1, ip="203.0.113.2").status_code == 201
        full = anon_upload(client, 2, ip="203.0.113.3")
        detail = assert_error(full, 429, "anon_queue_full")
        assert detail["message"].startswith("비로그인 검수 대기열이 가득 찼습니다.")

        member = upload(client, data=pack(scene()) + b"\0" * 64, headers=browser("member-session"))
        assert member.status_code == 201 and member.json()["verifiedAuthor"] is True
        queued = upload(client, data=pack(scene()) + b"\0" * 128, headers=browser("queue-session"))
        assert queued.status_code == 201 and queued.json()["status"] == "pending"

        pending = client.get(QUEUE, params={"status": "pending"}, headers=ADMIN).json()["items"]
        anonymous = next(item for item in pending if not item["verifiedAuthor"])
        assert client.post(f"{QUEUE}/{anonymous['id']}/reject", headers=ADMIN).status_code == 200
        assert anon_upload(client, 3, ip="203.0.113.3").status_code == 201  # room again


def pending_files(settings):
    return sorted((settings.submissions_dir / "pending").glob("*.glb"))


def test_queue_cap_holds_under_a_concurrent_burst(settings):
    settings.STUDIO_ANON_MAX_PENDING_TOTAL = 2
    with make_client(settings) as client:
        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(lambda n: anon_upload(client, n, ip=f"203.0.113.{n + 1}"), range(10)))
        statuses = sorted(res.status_code for res in results)
        assert statuses == [201] * 2 + [429] * 8, [res.text for res in results]
        assert all(res.json()["detail"]["code"] == "anon_queue_full" for res in results if res.status_code == 429)
        assert client.get(QUEUE, params={"status": "pending"}, headers=ADMIN).json()["total"] == 2
        assert len(pending_files(settings)) == 2


def test_store_enforces_the_cap_without_the_early_check(settings, monkeypatch):
    monkeypatch.setattr(SubmissionServices, "require_anonymous_queue_room", lambda self: None)
    settings.STUDIO_ANON_MAX_PENDING_TOTAL = 1
    with make_client(settings) as client:
        assert anon_upload(client, 0, ip="203.0.113.1").status_code == 201
        assert_error(anon_upload(client, 1, ip="203.0.113.2"), 429, "anon_queue_full")
        assert len(pending_files(settings)) == 1
        queued = upload(client, data=pack(scene()) + b"\0" * 64, headers=browser("queue-session"))
        assert queued.status_code == 201 and queued.json()["status"] == "pending"  # verified: not capped


def test_full_queue_does_not_use_up_the_ip_quota(settings):
    settings.STUDIO_ANON_MAX_PENDING_TOTAL = 1
    with make_client(settings, hour=RateLimiter(1, window_sec=3600.0)) as client:
        first = anon_upload(client, 0, ip="203.0.113.1")
        assert first.status_code == 201
        for n in range(1, 4):
            assert_error(anon_upload(client, n, ip="203.0.113.2"), 429, "anon_queue_full")
        assert client.post(f"{QUEUE}/{first.json()['id']}/reject", headers=ADMIN).status_code == 200
        second = anon_upload(client, 4, ip="203.0.113.2")
        assert second.status_code == 201  # its one slot was never spent
        assert client.post(f"{QUEUE}/{second.json()['id']}/reject", headers=ADMIN).status_code == 200
        assert_error(anon_upload(client, 5, ip="203.0.113.1"), 429, "anon_upload_rate_limited")


def test_unverified_author_is_not_shown_as_model_owner(anon):
    sub = anon_upload(anon, author="Alice").json()
    approved = anon.post(f"{QUEUE}/{sub['id']}/approve", headers=ADMIN)
    assert approved.status_code == 200 and approved.json()["status"] == "approved", approved.text
    detail = anon.get(f"{API}/models/{approved.json()['partId']}").json()
    assert detail["source"] == "community" and detail["latestSubmissionId"] == sub["id"]
    assert detail["owner"] is None


# --- GET /me ----------------------------------------------------------------------------------


def test_me_when_logged_out(anon):
    me = anon.get(API + "/me").json()
    assert me["authenticated"] is False and me["authRequired"] is True
    assert me["canUpload"] is True and me["canPublishImmediately"] is False and me["canConvert"] is False
    assert me["anonymousUploadAllowed"] is True and me["reason"] is None
    assert me["anonHourlyLimit"] == 10 and me["anonDailyLimit"] == 20


def test_me_when_logged_in(anon):
    me = anon.get(API + "/me", headers={"Cookie": "sffwiki_session=member-session"}).json()
    assert me["authenticated"] and me["canUpload"] and me["canPublishImmediately"] and me["canConvert"]
    assert me["anonymousUploadAllowed"] is True and me["anonHourlyLimit"] == 10 and me["anonDailyLimit"] == 20
    pending = anon.get(API + "/me", headers={"Cookie": "sffwiki_session=queue-session"}).json()
    assert pending["canUpload"] and pending["canConvert"] and not pending["canPublishImmediately"]
    blocked = anon.get(API + "/me", headers={"Cookie": "sffwiki_session=blocked"}).json()
    assert not blocked["canUpload"] and not blocked["canConvert"] and blocked["reason"] == "account_blocked"


def test_me_without_required_auth(anon, settings):
    settings.STUDIO_REQUIRE_AUTH = False
    me = anon.get(API + "/me").json()
    assert me["canUpload"] and me["canPublishImmediately"] and me["canConvert"]


def test_me_during_wiki_outage(settings):
    with make_client(settings, auth=DownWikiAuth()) as client:
        assert client.get(API + "/me").json()["canUpload"] is True
        with_cookie = client.get(API + "/me", headers={"Cookie": "sffwiki_session=alice"}).json()
        assert with_cookie["authUnavailable"] and with_cookie["canUpload"] is False
