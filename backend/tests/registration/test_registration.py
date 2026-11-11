"""디시 가입 신청 자동 승인 테스트 — 파서, 활동량 집계, 1:1 바인딩, 알림, Celery 작업."""

from pathlib import Path

import pytest

from app.integrations.dcinside import (
    DcFetchError,
    DcParseError,
    DcPostData,
    GalleryPost,
    parse_dc_post,
    parse_dc_url,
    parse_gallery_list,
    parse_gallog_page,
)
from app.integrations.http import FetchResult
from app.registration import tasks as task_module
from app.registration.alerts import ParseFailureMonitor
from app.registration.dc_client import GallogActivity, RegistrationDcClient
from app.registration.matcher import (
    has_registration_keyword,
    match_pending_usernames,
    normalize_wiki_username,
)
from app.registration.state import ApprovalState, BindingConflict
from app.registration.tasks import tick_check, verify_post
from app.registration.wiki_approval import WikiApprovalClient, WikiApprovalError

FIXTURES = Path(__file__).parents[1] / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def dc_pages(monkeypatch):
    """app.integrations.dcinside.client.fetch를 가로채 미리 정한 HTML을 돌려준다."""
    state = {"pages": [], "calls": 0}

    def fake_fetch(url, *, session=None, params=None, max_bytes=None):
        page = state["pages"][min(state["calls"], len(state["pages"]) - 1)]
        state["calls"] += 1
        return FetchResult(url=url, status=200, content=page.encode())

    monkeypatch.setattr("app.integrations.dcinside.client.fetch", fake_fetch)
    return state


def _client(fake_redis) -> RegistrationDcClient:
    return RegistrationDcClient(redis_client=fake_redis, request_delay=0)


def test_gallery_and_view_extract_uid():
    posts = parse_gallery_list(fixture("registration_gallery_list.html"))
    assert posts == [
        GalleryPost(
            106,
            "가입 신청합니다",
            "https://gall.dcinside.com/mgallery/board/view/?id=upza&no=106",
            "mjatalmo",
        )
    ]
    parsed = parse_dc_post(fixture("registration_post_view.html"), parse_dc_url(posts[0].url))
    assert parsed.author_uid == "mjatalmo"
    assert parsed.body_text == "위키 계정은 test_user 입니다."


def test_gallog_total_and_private_are_distinct():
    public = parse_gallog_page(fixture("registration_gallog_public.html"))
    private = parse_gallog_page(fixture("registration_gallog_private.html"))
    assert (public.total_count, public.private) == (1152, False)
    assert (private.total_count, private.private) == (37, True)
    with pytest.raises(DcParseError) as exc_info:
        parse_gallog_page("<html><body>changed</body></html>")
    assert exc_info.value.code == "SCHEMA"


def test_single_gallery_total_returns_without_pagination(fake_redis, dc_pages):
    dc_pages["pages"] = [fixture("registration_gallog_public.html")]
    result = _client(fake_redis).count_gallery_activity("mjatalmo", "SFF", threshold=100)
    assert (result.post_count, result.threshold_reached) == (1152, True)
    assert dc_pages["calls"] == 1


def test_private_gallog_is_cached(fake_redis, dc_pages):
    dc_pages["pages"] = [fixture("registration_gallog_private.html")]
    client = _client(fake_redis)
    assert client.count_gallery_activity("realize4724", "SFF", threshold=100).private
    assert client.count_gallery_activity("realize4724", "SFF", threshold=100).private
    assert dc_pages["calls"] == 1


def test_empty_http_200_is_not_treated_as_private(fake_redis, dc_pages):
    dc_pages["pages"] = ["  "]
    with pytest.raises(DcFetchError) as exc_info:
        _client(fake_redis).count_gallery_activity("realize4724", "SFF", threshold=100)
    assert exc_info.value.code == "EMPTY"


def test_threshold_stops_after_first_page(fake_redis, dc_pages):
    rows = "".join("<li><span class='gall_name'>SFF</span></li>" for _ in range(100))
    dc_pages["pages"] = [
        f"<html><body><h2>게시글(250)</h2><ul class='cont_listbox'>{rows}</ul><a href='?page=2'>다음</a></body></html>"
    ]
    result = _client(fake_redis).count_gallery_activity("someone", "SFF", threshold=100)
    assert result.post_count == 100
    assert dc_pages["calls"] == 1


def test_invalid_uid_is_not_retryable(fake_redis):
    with pytest.raises(DcParseError) as exc_info:
        _client(fake_redis).count_gallery_activity("bad uid!", "SFF", threshold=1)
    assert exc_info.value.retryable is False


def test_username_matching():
    assert normalize_wiki_username("Ｔest__User") == "test user"
    assert has_registration_keyword("위키 가입 요청")
    assert match_pending_usernames(
        "제 계정은 test_user 입니다. contest_user는 아닙니다.", ["Test User", "Other"]
    ) == ["Test User"]
    assert match_pending_usernames("prefixTestUserSuffix", ["TestUser"]) == []
    assert len(match_pending_usernames("Alpha / Beta", ["Alpha", "Beta"])) == 2


def test_state_enforces_one_to_one_bindings(tmp_path):
    state = ApprovalState(str(tmp_path / "approvals.sqlite3"))
    assert state.register_post(GalleryPost(1, "가입", "https://example.test/1", "uid1"))
    assert not state.register_post(GalleryPost(1, "가입", "https://example.test/1", "uid1"))
    assert state.register_post(GalleryPost(2, "가입", "https://example.test/2", "uid2"))
    state.reserve_binding(1, "uid1", "TestUser")
    state.reserve_binding(1, "uid1", "TestUser")
    with pytest.raises(BindingConflict):
        state.reserve_binding(2, "uid1", "OtherUser")
    with pytest.raises(BindingConflict):
        state.reserve_binding(2, "uid2", "testuser")


def test_parse_failure_alerts_once_then_reports_recovery(fake_redis, monkeypatch):
    messages = []
    monkeypatch.setattr(
        "app.registration.alerts.append_admin_log",
        lambda message, **kw: messages.append(kw["step"]),
    )
    monitor = ParseFailureMonitor(fake_redis)
    for _ in range(4):
        monitor.record_failure("gallog", "selector missing")
    assert messages == ["parser_failure"]
    assert monitor.circuit_open("gallog")
    monitor.record_success("gallog")
    assert messages == ["parser_failure", "parser_recovery"]


# ─── Celery 작업 ───────────────────────────────────────────────────────────


def test_tasks_have_names_and_rate_limit():
    assert tick_check.name == "registration.tick_check"
    assert verify_post.name == "registration.verify_post"
    assert verify_post.rate_limit == "10/m"


@pytest.fixture
def approval_env(tmp_path, monkeypatch):
    db_path = str(tmp_path / "approvals.sqlite3")
    monkeypatch.setattr("app.core.config.settings.AUTO_APPROVAL_DB_PATH", db_path)
    monkeypatch.setattr("app.core.config.settings.AUTO_APPROVAL_DRY_RUN", True)
    monkeypatch.setattr(task_module, "_log", lambda *args, **kwargs: None)
    task_module._state_for.cache_clear()

    class FakeDcClient:
        activity = GallogActivity("uid77", "SFF", 100, 100, threshold_reached=True)

        def __init__(self, **kwargs):
            pass

        def fetch_post(self, url):
            return DcPostData(
                source_url=url,
                gallery_id="upza",
                gallery_type="mgallery",
                post_no=77,
                title="가입 신청",
                gallery_name="upza",
                author="tester",
                posted_at="",
                body_text="TestUser",
                author_uid="uid77",
            )

        def count_gallery_activity(self, *args, **kwargs):
            return self.activity

    class FakeWikiClient:
        removed: list = []

        def user_groups(self, username):
            return username, ("*", "user", "pending")

        def list_pending_users(self):
            return ["TestUser"]

        def remove_pending(self, username, *, reason):
            from app.registration.wiki_approval import ApprovalResult

            FakeWikiClient.removed.append(username)
            return ApprovalResult(username, ("pending",), ("*", "user"))

    monkeypatch.setattr(task_module, "RegistrationDcClient", FakeDcClient)
    monkeypatch.setattr(task_module, "WikiApprovalClient", FakeWikiClient)
    state = ApprovalState(db_path)
    state.register_post(GalleryPost(77, "가입 신청", "https://example.test/77", "uid77"))
    state.mark_queued(77)
    return state, FakeDcClient, FakeWikiClient


def test_verify_dry_run_is_idempotent(approval_env):
    state, _, wiki = approval_env
    first = verify_post.apply(args=[77]).get(propagate=True)
    second = verify_post.apply(args=[77]).get(propagate=True)
    assert first == {"status": "dry_run", "username": "TestUser"}
    assert second["idempotent"] is True
    assert state.binding_for_post(77) == ("uid77", "TestUser")
    assert wiki.removed == []


def test_verify_approves_when_not_dry_run(approval_env, monkeypatch):
    _, _, wiki = approval_env
    monkeypatch.setattr("app.core.config.settings.AUTO_APPROVAL_DRY_RUN", False)
    wiki.removed = []
    assert verify_post.apply(args=[77]).get(propagate=True) == {
        "status": "approved",
        "username": "TestUser",
    }
    assert wiki.removed == ["TestUser"]


def test_dry_run_promotion_is_explicit_idempotent_and_revalidates(approval_env, monkeypatch):
    state, dc, wiki = approval_env
    verify_post.apply(args=[77]).get(propagate=True)
    monkeypatch.setattr("app.core.config.settings.AUTO_APPROVAL_DRY_RUN", False)
    assert verify_post.apply(args=[77]).get(propagate=True)["status"] == "dry_run"
    assert state.promote_dry_run(77, operator="operator", reason="start live")
    assert not state.promote_dry_run(77, operator="operator", reason="same request")
    dc.activity = GallogActivity("uid77", "SFF", 1, 1, threshold_reached=False)
    assert verify_post.apply(args=[77]).get(propagate=True)["status"] == "rejected"
    assert wiki.removed == []


def test_successful_rights_write_with_lost_response_reconciles_without_rewrite(
    approval_env, monkeypatch
):
    state, _, wiki = approval_env
    monkeypatch.setattr("app.core.config.settings.AUTO_APPROVAL_DRY_RUN", False)
    writes = []

    def lose(self, username, *, reason):
        writes.append(reason)
        raise WikiApprovalError("response lost after successful write")

    monkeypatch.setattr(wiki, "remove_pending", lose)
    monkeypatch.setattr(
        wiki,
        "reconcile_attempt",
        lambda self, attempt: {"status": "confirmed", "log_id": 42},
        raising=False,
    )
    first = verify_post.apply(args=[77]).get(propagate=True)
    assert first["status"] == "uncertain"
    assert state.get_post(77).status == "uncertain"
    second = verify_post.apply(args=[77]).get(propagate=True)
    assert second["status"] == "approved" and second["reconciled"]
    assert len(writes) == 1


def test_missing_pending_without_our_rights_log_is_manual_review(approval_env, monkeypatch):
    state, _, wiki = approval_env
    state.begin_attempt(77, "TestUser", ["pending"])
    monkeypatch.setattr(
        wiki,
        "reconcile_attempt",
        lambda self, attempt: {"status": "external_change"},
        raising=False,
    )
    assert verify_post.apply(args=[77]).get(propagate=True)["status"] == "needs_review"
    assert not wiki.removed


def test_discovery_reads_backlog_pages_before_advancing_cursor(tmp_path, monkeypatch):
    state = ApprovalState(str(tmp_path / "pages.sqlite3"))
    state.set_cursor(100)

    def page(number):
        return [
            GalleryPost(n, "가입 신청", f"https://example.test/{n}", f"uid{n}")
            for n in range(201 - number * 50, 251 - number * 50)
        ]

    class Pages:
        def fetch_gallery_list(self, gallery_id, page=1):
            return {1: page_data[1], 2: page_data[2]}.get(
                page, [GalleryPost(100, "old", "https://example.test/100", "u")]
            )

    page_data = {1: page(1), 2: page(2)}
    monkeypatch.setattr(task_module, "RegistrationDcClient", Pages)
    monkeypatch.setattr(task_module.verify_post, "apply_async", lambda **kwargs: None)
    monkeypatch.setattr(task_module, "DISCOVERY_MAX_PAGES", 1)
    monitor = type("Monitor", (), {"record_success": lambda *a: None})()
    first = task_module._discover_and_enqueue(state, monitor)
    assert first["scan_pending"] and state.get_cursor() == 100
    monkeypatch.setattr(task_module, "DISCOVERY_MAX_PAGES", 20)
    task_module._discover_and_enqueue(state, monitor)
    assert state.get_cursor() == 200
    assert all(state.get_post(n) is not None for n in range(101, 201))


def test_verify_rejects_low_activity(approval_env):
    state, dc, _ = approval_env
    dc.activity = GallogActivity("uid77", "SFF", 3, 3, threshold_reached=False)
    result = verify_post.apply(args=[77]).get(propagate=True)
    assert result == {"status": "rejected", "reason": "activity", "count": 3}
    assert state.get_post(77).status == "rejected"


# ─── 위키 승인 클라이언트 ──────────────────────────────────────────────────


class StubApi:
    def __init__(self, removed):
        self.removed = removed
        self.did_remove = False

    def token(self, token_type):
        assert token_type in {"login", "userrights"}
        return token_type + "-token"

    def get(self, **params):
        if params.get("list") == "users":
            groups = ["*", "user"] if self.did_remove else ["*", "user", "pending"]
            return {"query": {"users": [{"name": "TestUser", "groups": groups}]}}
        raise AssertionError(params)

    def post(self, **params):
        if params.get("action") == "login":
            assert params["lgtoken"] == "login-token"
            return {"login": {"result": "Success"}}
        if params.get("action") == "userrights":
            assert params["token"] == "userrights-token"
            self.did_remove = bool(self.removed)
            return {"userrights": {"removed": self.removed}}
        raise AssertionError(params)


def test_userrights_requires_removed_pending_and_rechecks_groups():
    with pytest.raises(WikiApprovalError):
        WikiApprovalClient(api=StubApi([]), username="Svc@auto", password="pw").remove_pending(
            "testuser", reason="t"
        )
    result = WikiApprovalClient(
        api=StubApi(["pending"]), username="Svc@auto", password="pw"
    ).remove_pending("testuser", reason="t")
    assert result.username == "TestUser"
    assert "pending" not in result.final_groups


def test_login_requires_bot_password_name():
    with pytest.raises(WikiApprovalError, match="Bot Password"):
        WikiApprovalClient(api=StubApi([]), username="plain", password="pw").login()
