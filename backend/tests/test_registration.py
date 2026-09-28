from pathlib import Path

import fakeredis
import pytest
from celery import Celery

from app.integrations.dcinside.models import DcPostData
from app.integrations.dcinside.parser import parse_dc_post
from app.integrations.dcinside.url_validator import parse_dc_url
from app.registration.alerts import ParseFailureMonitor
from app.registration.dc_client import (
    DcFailureKind,
    DcRegistrationClient,
    GalleryPost,
    GallogActivity,
    RegistrationDcError,
)
from app.registration.matcher import (
    has_registration_keyword,
    match_pending_usernames,
    normalize_wiki_username,
)
from app.registration.state import ApprovalState, BindingConflict
from app.registration.tasks import _register_tasks
from app.registration.wiki_approval import WikiApprovalClient, WikiApprovalError

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeResponse:
    status_code = 200

    def __init__(self, text: str):
        self.text = text
        self.content = text.encode()


class FakeSession:
    def __init__(self, pages: list[str]):
        self.pages = pages
        self.headers = {}
        self.calls = 0

    def get(self, *args, **kwargs):
        page = self.pages[min(self.calls, len(self.pages) - 1)]
        self.calls += 1
        return FakeResponse(page)


def test_gallery_and_view_extract_mjatalmo():
    posts = DcRegistrationClient.parse_gallery_list(fixture("registration_gallery_list.html"))
    assert posts == [
        GalleryPost(
            106,
            "가입 신청합니다",
            "https://gall.dcinside.com/mgallery/board/view/?id=upza&no=106",
            "mjatalmo",
        )
    ]

    url = posts[0].url
    parsed = parse_dc_post(
        fixture("registration_post_view.html"),
        parse_dc_url(url),
    )
    assert parsed.author_uid == "mjatalmo"
    assert parsed.body_text == "위키 계정은 test_user 입니다."


def test_gallog_total_and_private_are_distinct():
    public = DcRegistrationClient.parse_gallog_page(fixture("registration_gallog_public.html"))
    private = DcRegistrationClient.parse_gallog_page(fixture("registration_gallog_private.html"))
    assert public.total_count == 1152
    assert public.private is False
    assert private.total_count == 37
    assert private.private is True

    with pytest.raises(RegistrationDcError) as exc_info:
        DcRegistrationClient.parse_gallog_page("<html><body>changed</body></html>")
    assert exc_info.value.kind == DcFailureKind.SCHEMA


def test_single_gallery_total_returns_1152_without_pagination():
    session = FakeSession([fixture("registration_gallog_public.html")])
    client = DcRegistrationClient(
        session=session,
        redis_client=fakeredis.FakeRedis(decode_responses=True),
        request_delay=0,
    )
    result = client.count_gallery_activity("mjatalmo", "SFF", threshold=100)
    assert result.post_count == 1152
    assert result.threshold_reached is True
    assert session.calls == 1


def test_private_gallog_returns_permanent_result_and_is_cached():
    session = FakeSession([fixture("registration_gallog_private.html")])
    fake_redis = fakeredis.FakeRedis(decode_responses=True)
    client = DcRegistrationClient(
        session=session,
        redis_client=fake_redis,
        request_delay=0,
    )
    first = client.count_gallery_activity("realize4724", "SFF", threshold=100)
    second = client.count_gallery_activity("realize4724", "SFF", threshold=100)
    assert first.private is True
    assert second.private is True
    assert session.calls == 1


def test_empty_http_200_is_not_treated_as_private():
    client = DcRegistrationClient(
        session=FakeSession([""]),
        redis_client=fakeredis.FakeRedis(decode_responses=True),
        request_delay=0,
    )
    with pytest.raises(RegistrationDcError) as exc_info:
        client.count_gallery_activity("realize4724", "SFF", threshold=100)
    assert exc_info.value.kind == DcFailureKind.EMPTY


def test_threshold_stops_after_first_page():
    rows = "".join("<li><span class='gall_name'>SFF</span></li>" for _ in range(100))
    html = (
        "<html><body><h2>게시글(250)</h2><ul class='cont_listbox'>"
        f"{rows}</ul><a href='?page=2'>다음</a></body></html>"
    )
    session = FakeSession([html])
    client = DcRegistrationClient(
        session=session,
        redis_client=fakeredis.FakeRedis(decode_responses=True),
        request_delay=0,
    )
    result = client.count_gallery_activity("someone", "SFF", threshold=100)
    assert result.post_count == 100
    assert session.calls == 1


def test_mediawiki_username_normalization_and_exact_matching():
    assert normalize_wiki_username("Ｔest__User") == "test user"
    assert has_registration_keyword("위키 가입 요청")
    assert match_pending_usernames(
        "제 계정은 test_user 입니다. contest_user는 아닙니다.",
        ["Test User", "Other"],
    ) == ["Test User"]
    assert match_pending_usernames("prefixTestUserSuffix", ["TestUser"]) == []
    assert len(match_pending_usernames("Alpha / Beta", ["Alpha", "Beta"])) == 2


def test_state_enforces_one_to_one_bindings(tmp_path):
    state = ApprovalState(str(tmp_path / "approvals.sqlite3"))
    first = GalleryPost(1, "가입", "https://example.test/1", "uid1")
    second = GalleryPost(2, "가입", "https://example.test/2", "uid2")
    assert state.register_post(first)
    assert not state.register_post(first)
    assert state.register_post(second)
    state.reserve_binding(1, "uid1", "TestUser")
    state.reserve_binding(1, "uid1", "TestUser")
    with pytest.raises(BindingConflict):
        state.reserve_binding(2, "uid1", "OtherUser")
    with pytest.raises(BindingConflict):
        state.reserve_binding(2, "uid2", "testuser")


def test_parse_failure_alerts_once_then_reports_recovery(monkeypatch):
    messages = []
    monkeypatch.setattr(
        "app.registration.alerts.append_admin_log",
        lambda message, **kwargs: messages.append((message, kwargs["step"])),
    )
    monitor = ParseFailureMonitor(fakeredis.FakeRedis(decode_responses=True))
    monitor.record_failure("gallog", "selector missing")
    monitor.record_failure("gallog", "selector missing")
    monitor.record_failure("gallog", "selector missing")
    monitor.record_failure("gallog", "selector missing")
    assert [step for _, step in messages] == ["parser_failure"]
    assert monitor.circuit_open("gallog")
    monitor.record_success("gallog")
    assert [step for _, step in messages] == ["parser_failure", "parser_recovery"]


def test_registration_celery_tasks_have_names_and_rate_limit():
    app = Celery("registration-test", broker="memory://", backend="cache+memory://")
    tick, verify = _register_tasks(app)
    assert tick.name == "registration.tick_check"
    assert verify.name == "registration.verify_post"
    assert verify.rate_limit == "10/m"


def test_verify_task_dry_run_is_idempotent(tmp_path, monkeypatch):
    import app.registration.tasks as task_module

    db_path = str(tmp_path / "task-approvals.sqlite3")
    monkeypatch.setattr("app.core.config.settings.AUTO_APPROVAL_DB_PATH", db_path)
    monkeypatch.setattr("app.core.config.settings.AUTO_APPROVAL_DRY_RUN", True)
    fake_redis = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(task_module, "_redis", lambda: fake_redis)
    monkeypatch.setattr(task_module, "_log", lambda *args, **kwargs: None)

    class FakeDcClient:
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
            return GallogActivity("uid77", "SFF", 100, 100, threshold_reached=True)

    class FakeWikiClient:
        def list_pending_users(self):
            return ["TestUser"]

    monkeypatch.setattr(task_module, "DcRegistrationClient", FakeDcClient)
    monkeypatch.setattr(task_module, "WikiApprovalClient", FakeWikiClient)

    state = ApprovalState(db_path)
    state.register_post(GalleryPost(77, "가입 신청", "https://example.test/77", "uid77"))
    state.mark_queued(77)
    app = Celery("registration-eager", broker="memory://", backend="cache+memory://")
    _, verify = _register_tasks(app)
    first = verify.apply(args=[77]).get(propagate=True)
    second = verify.apply(args=[77]).get(propagate=True)
    assert first == {"status": "dry_run", "username": "TestUser"}
    assert second["idempotent"] is True
    assert state.binding_for_post(77) == ("uid77", "TestUser")


class StubWikiClient(WikiApprovalClient):
    def __init__(self, removed):
        super().__init__(username="Service@auto", password="password")
        self.removed = removed

    def login(self):
        self._authenticated = True

    def _api(self, *, method="GET", **params):
        if params.get("meta") == "tokens":
            return {"query": {"tokens": {"csrftoken": "token"}}}
        if params.get("list") == "users":
            groups = ["*", "user"] if getattr(self, "did_remove", False) else ["*", "pending"]
            return {"query": {"users": [{"name": "TestUser", "groups": groups}]}}
        if params.get("action") == "userrights":
            self.did_remove = bool(self.removed)
            return {"userrights": {"removed": self.removed}}
        raise AssertionError(params)


def test_userrights_requires_removed_pending_and_rechecks_groups():
    with pytest.raises(WikiApprovalError):
        StubWikiClient([]).remove_pending("testuser", reason="test")
    result = StubWikiClient(["pending"]).remove_pending("testuser", reason="test")
    assert result.username == "TestUser"
    assert "pending" not in result.final_groups
