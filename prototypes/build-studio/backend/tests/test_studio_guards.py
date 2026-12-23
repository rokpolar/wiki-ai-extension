"""Rate-limit identities, admin failures, account names, titles, probes and cache headers."""

import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.adapters.storage import RateLimiter
from app.adapters.wiki_auth import WikiAuthUnavailable, WikiEditFailed, WikiPageCreator, WikiSessionAuth, WikiUser
from app.adapters.wiki_verifier import WikiPageVerifier
from app.api.http_guards import _is_trusted_proxy
from app.api.main import create_app
from app.config import StudioSettings
from app.domain.wiki_titles import build_wiki_page_url, clean_product_title, clean_title
from test_model_submissions import (ADMIN, API, BROWSER, CARD, SERVICE, FakeWikiAuth, auth_client, own_card, pack,
                                    render_ready, scene, upload)
from test_studio_api import build_payload
from test_studio_revisions import detail, rollback
from test_studio_tokens import ALICE

PROXY = "10.9.0.7"


def make_settings(tmp_path, **extra):
    return StudioSettings(**{**dict(
        _env_file=None, STUDIO_DB_PATH=str(tmp_path / "s.db"), STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"), STUDIO_ADMIN_TOKEN="test-token",
        STUDIO_SERVICE_TOKEN="svc-token", SFFWIKI_MEDIAWIKI_API_URL="https://sffwiki.org/api.php"), **extra})


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def service(name, token="svc-token"):
    return {"X-Studio-Service-Token": token, "X-Studio-On-Behalf-Of": name}


# --- proxies ------------------------------------------------------------------------------------


def test_trusted_proxy_setting(tmp_path):
    networks = make_settings(tmp_path, STUDIO_TRUSTED_PROXY_CIDRS="10.9.0.0/24, 192.0.2.5,2001:db8::/64").trusted_proxies
    for peer, trusted in [("10.9.0.7", True), ("10.9.1.7", False), ("192.0.2.5", True), ("192.0.2.6", False),
                          ("2001:db8::9", True), ("127.0.0.1", True), ("172.18.0.1", True), ("172.18.0.5", False),
                          ("testclient", False)]:
        assert _is_trusted_proxy(peer, networks) is trusted
    for bad in ("0.0.0.0/0", "::/0", "10.9.0.7/24", "proxy.example"):
        with pytest.raises(ValidationError):
            make_settings(tmp_path, STUDIO_TRUSTED_PROXY_CIDRS=bad)


@pytest.mark.parametrize("cidrs,statuses", [("", [200, 429]), (PROXY, [200, 200])])
def test_client_address_behind_a_configured_proxy(tmp_path, cidrs, statuses):
    app = create_app(make_settings(tmp_path, STUDIO_TRUSTED_PROXY_CIDRS=cidrs), read_limiter=RateLimiter(1))
    client = TestClient(app, client=(PROXY, 1))
    assert [client.get(API + "/catalog", headers={"X-Real-IP": ip}).status_code
            for ip in ("198.51.100.1", "198.51.100.2")] == statuses


# --- service requests ---------------------------------------------------------------------------


def limited(settings, **limiters):
    client, auth = auth_client(settings)
    auth.service_user = lambda name: WikiUser(True, name, len(name), ("*", "user"))
    app = create_app(settings, adapter=client.adapter, wiki_verifier=WikiPageVerifier(
        settings, client.adapter, client.wiki.get), wiki_auth=auth, **limiters)
    return TestClient(app)


READS = [("read_limiter", "/catalog", {}), ("read_limiter", "/submissions", {}),
         ("read_limiter", "/submissions/mine", {}), ("read_limiter", "/resolve-parts", {"title": CARD}),
         ("read_limiter", "/models/cooler-nh-l9a-am5", {})]


@pytest.mark.parametrize("limiter,path,params", READS)
def test_service_reads_count_per_account(settings, limiter, path, params):
    client = limited(settings, **{limiter: RateLimiter(1)})

    def status(headers):
        return client.get(API + path, params=params, headers=headers).status_code

    assert status(service("Alice")) != 429
    assert status(service("alice")) == 429  # one account, however it is spelled
    assert status(service("ALICE")) != 429  # a different account
    assert status(service("Bob")) != 429


def test_unverified_service_headers_stay_on_the_address_limit(settings):
    for headers in (lambda i: {"X-Studio-On-Behalf-Of": f"User{i}"}, lambda i: service(f"User{i}", "wrong"),
                    lambda i: service(f"User{i}", ""), lambda i: service(f"bad|{i}"), lambda i: service(""),
                    lambda i: {**service(f"User{i}"), "X-Studio-Admin-Token": "wrong"}):
        client = limited(settings, read_limiter=RateLimiter(1))
        assert client.get(API + "/catalog", headers=headers(1)).status_code == 200
        assert client.get(API + "/catalog", headers=headers(2)).status_code == 429
    settings.STUDIO_SERVICE_TOKEN = None
    client = limited(settings, read_limiter=RateLimiter(1))
    assert client.get(API + "/catalog", headers=service("A", "")).status_code == 200
    assert client.get(API + "/catalog", headers=service("B", "")).status_code == 429


def test_service_writes_and_wiki_lookups_count_per_account(tmp_path):
    settings = make_settings(tmp_path, STUDIO_WIKI_RATE_LIMIT_PER_MIN=1)
    client = limited(settings, upload_limiter=RateLimiter(1), validate_limiter=RateLimiter(1),
                     render_limiter=RateLimiter(1))
    glb = {"file": ("card.glb", pack(scene()), "model/gltf-binary")}
    shapes = [{"kind": "box", "name": "card", "center": [0, 0, 0], "size": [137, 40, 304]}]
    calls = {
        "verify": lambda h: client.get(API + "/wiki/verify", params={"title": CARD}, headers=h),
        "validate": lambda h: client.post(API + "/validate", data={"category": "gpu"}, files=glb, headers=h),
        "upload": lambda h: client.post(API + "/submissions", data={"category": "gpu", "wikiTitle": CARD},
                                        files=glb, headers=h),
        "render": lambda h: client.post(API + "/render", headers=h, json={
            "title": CARD, "category": "gpu", "shapes": shapes, "wait": False}),
    }
    for name, call in calls.items():
        assert call(service("Alice")).status_code != 429, name
        assert call(service("alice")).status_code == 429, name
        assert call(service("Bob")).status_code != 429, name


def test_body_limit_applies_before_authentication(settings):
    settings.STUDIO_MAX_UPLOAD_BYTES = 1000
    client = limited(settings)
    big = {"file": ("card.glb", b"x" * 400_000, "model/gltf-binary")}
    for headers in ({}, service("Alice"), service("Alice", "wrong")):
        res = client.post(API + "/submissions", data={"category": "gpu", "wikiTitle": CARD}, files=big, headers=headers)
        assert res.status_code == 413


def test_only_wrong_admin_tokens_are_limited(settings):
    client = limited(settings, admin_failure_limiter=RateLimiter(2))
    pending = upload(client, headers=service("Alice")).json()["id"]
    attempts = [
        lambda h: client.post(f"{API}/submissions/{pending}/reject", headers=h),
        lambda h: client.get(API + "/submissions", params={"status": "pending"}, headers=h),
        lambda h: client.get(f"{API}/submissions/{pending}", headers=h),
        lambda h: client.get(API + "/wiki/audit", params={"live": "true"}, headers=h),
        lambda h: client.post(f"{API}/submissions/{pending}/approve", headers=h),
    ]
    wrong = {"X-Studio-Admin-Token": "guess"}
    assert [attempt(wrong).status_code for attempt in attempts] == [403, 403, 429, 429, 429]
    blocked = attempts[0](wrong)
    assert blocked.json()["detail"]["code"] == "admin_auth_rate_limited" and int(blocked.headers["Retry-After"]) >= 1
    # The administrator, at the same address, is unaffected; a request without a token is only refused.
    assert attempts[1]({}).status_code == 403
    for _ in range(5):
        assert attempts[1](ADMIN).status_code == 200
    assert attempts[4](ADMIN).json()["status"] == "approved"


# --- account names ------------------------------------------------------------------------------


def test_service_user_follows_mediawiki_spelling(settings):
    asked = []

    def wiki(url, params, cookies):
        asked.append(params["ususers"])
        name = params["ususers"].replace("_", " ")
        return {"query": {"users": [{"name": name[:1].upper() + name[1:], "userid": 7, "groups": ["*", "user"]}]}}

    auth = WikiSessionAuth(settings, wiki)
    user = auth.service_user("case_builder")
    assert (user.username, user.user_id) == ("Case builder", 7)
    for answer in ("CASE BUILDER", "Somebody else"):
        auth = WikiSessionAuth(settings, lambda *a, name=answer: {
            "query": {"users": [{"name": name, "userid": 8, "groups": ["*", "user"]}]}})
        with pytest.raises(WikiAuthUnavailable):
            auth.service_user("case builder")


def test_service_submission_records_the_real_account(settings):
    client, auth = auth_client(settings, alice=ALICE)
    auth.service_user = lambda name: ALICE if name == "Alice" else WikiUser(False)
    with client:
        sub = upload(client, headers=service("alice")).json()
        assert (sub["author"], sub["wikiUserId"]) == ("Alice", ALICE.user_id)
        # The same account in a browser owns it; one that differs only in case does not.
        mine = client.get(API + "/submissions/mine", headers={**BROWSER, "Cookie": "sffwiki_session=alice"}).json()
        assert [item["id"] for item in mine["items"]] == [sub["id"]]
        assert client.get(API + "/submissions/mine", headers=service("ALICE")).json()["total"] == 0

        job = render_ready(client, settings, service("alice"))
        assert client.get(f"{API}/render/{job}", headers=service("Alice")).status_code == 200
        assert client.get(f"{API}/render/{job}", headers=service("ALICE")).status_code == 403


# --- titles and links ---------------------------------------------------------------------------


def test_titles_that_cannot_be_products():
    for title in [*(f"A{char}B" for char in "#[]{}<>|\x00\x1f\x7f\x85"), "File:A", "사용자:A", "분류: A", ":A", "", " "]:
        with pytest.raises(ValueError):
            clean_title(title)
    for title in ("대문", " 대문 ", "Main_Page", "main page", "FormD T1/후기/1", "FormD T1/후기", "후기/FormD T1",
                  "FormD T1/ 후기 /1"):
        with pytest.raises(ValueError):
            clean_product_title(title)
    for title in ("Project Zero: Mini", "A:B / C", "대문자 케이스", "Terra/Jade", "후기형 케이스", "C++ (2024)"):
        assert clean_product_title(title) == title


def test_product_titles_are_enforced_everywhere(settings):
    client, _ = auth_client(settings)
    with client:
        client.wiki.add("대문")
        client.wiki.add("Home", to="대문")
        for title in ("대문", "Home", f"{CARD}/후기/1", "A[B]"):
            assert client.get(API + "/wiki/verify", params={"title": title}).status_code == 422, title
            assert upload(client, title, headers=SERVICE).status_code == 422, title
        assert client.get(API + "/submissions", headers=ADMIN).json()["total"] == 0

    calls = []
    creator = WikiPageCreator(settings, http=lambda *a: calls.append(a))
    for title in ("대문", f"{CARD}/후기/1", "사용자:A", "A#B"):
        with pytest.raises(ValueError):
            creator.create_if_missing(title, {"sffwiki_session": "x"})
    assert calls == []
    with pytest.raises(WikiEditFailed):
        creator.create_if_missing("Project Zero: Mini", {"sffwiki_session": "x"})
    assert calls


def test_page_links_follow_the_configured_site(tmp_path):
    assert build_wiki_page_url("A B", "https://wiki.example/") == "https://wiki.example/index.php/A_B"
    settings = make_settings(tmp_path, SFFWIKI_SITE_URL="https://wiki.example")
    client, _ = auth_client(settings)
    with client:
        page = client.get(API + "/wiki/verify", params={"title": "New Product"}).json()
        assert page["createUrl"].startswith("https://wiki.example/index.php/New_Product")
        assert upload(client, "New Product", headers=SERVICE).json()["wikiUrl"] == (
            "https://wiki.example/index.php/New_Product")


def test_verifier_sends_the_internal_api_headers(tmp_path, monkeypatch):
    sent = {}

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {}

    def get(url, **kwargs):
        sent.update(kwargs["headers"])
        return Reply()

    monkeypatch.setattr("app.adapters.wiki_verifier.httpx.get", get)
    settings = make_settings(tmp_path, SFFWIKI_MEDIAWIKI_API_URL="http://mediawiki/api.php")
    WikiPageVerifier(settings, None)._query(action="query")
    assert sent["Host"] == "sffwiki.org" and sent["X-Forwarded-Proto"] == "https"


# --- lookups ------------------------------------------------------------------------------------


def test_resolve_parts_takes_repeated_and_legacy_titles(settings, tmp_path):
    client = limited(settings)

    def resolve(params):
        res = client.get(API + "/resolve-parts", params=params)
        return res.status_code, sorted(res.json().get("resolved", {}))

    assert resolve([("title", CARD), ("title", " FormD T1 V2.1 "), ("title", " ")]) == (200, sorted([CARD, "FormD T1 V2.1"]))
    assert resolve({"titles": f"{CARD}, FormD T1 V2.1,"}) == (200, sorted([CARD, "FormD T1 V2.1"]))
    assert resolve([("title", CARD), ("titles", "FormD T1 V2.1")]) == (200, [CARD])
    assert resolve([("title", " "), ("titles", CARD)]) == (200, [CARD])
    for params in ({}, {"title": " "}, {"titles": " , "}):
        assert resolve(params)[0] == 422
    assert resolve([("title", "x" * 1000)] * 2)[0] == 200
    assert resolve([("title", "x" * 1000)] * 2 + [("title", "y")])[0] == 422
    assert resolve([("title", "x" * 1500), ("titles", "y" * 501)])[0] == 422
    assert resolve({"titles": "x" * 2001})[0] == 422

    # A title with a comma works only as a repeated parameter.
    client, _ = auth_client(make_settings(tmp_path / "comma"))
    with client:
        client.wiki.add("Fan, Black")
        assert upload(client, "Fan, Black", headers=ADMIN, autoApprove="true").status_code == 201
        assert list(client.get(API + "/resolve-parts", params={"title": "Fan, Black"}).json()["resolved"]) == ["Fan, Black"]


def test_model_detail_names_the_render_job_being_served(settings):
    settings.STUDIO_RENDER_RATE_LIMIT_PER_MIN = 1000
    client, _ = auth_client(settings)
    with client:
        gpu = client.get(API + "/resolve-parts", params={"title": CARD}).json()["resolved"][CARD]["id"]

        def served():
            page = client.get(API + "/wiki/verify", params={"title": CARD, "category": "gpu"}).json()
            model = detail(client, gpu)
            assert model["glbUrl"] == page["existingGlbUrl"] and model["renderJobId"] == page["existingRenderJobId"]
            return model["renderJobId"]

        assert served() is None  # official model
        own_card(client, "Member")
        assert served() is None  # uploaded, not rendered
        jobs = []
        for size in (4, 8):
            jobs.append(render_ready(client, settings, SERVICE, glb=pack(scene()) + b"\0" * size))
            assert client.post(f"{API}/render/{jobs[-1]}/register", headers=SERVICE).json()["status"] == "approved"
            assert served() == jobs[-1]
        # A newer submission still in review is not what is served.
        queued = render_ready(client, settings, SERVICE, glb=pack(scene()) + b"\0" * 12)
        client.post(f"{API}/render/{queued}/register", headers=SERVICE, json={"publish": False})
        assert served() == jobs[1]
        assert rollback(client, ADMIN, 2, gpu).status_code == 200
        assert served() == jobs[0]
        assert rollback(client, ADMIN, 1, gpu).status_code == 200
        assert served() is None


# --- builds, probes and static files --------------------------------------------------------------


def test_saving_a_build_does_not_block_the_event_loop(settings, monkeypatch):
    import anyio
    import httpx

    app = create_app(settings)
    entered, release = threading.Event(), threading.Event()
    from app.adapters.storage import SqliteBuildStore
    create = SqliteBuildStore.create

    def slow(self, payload):
        entered.set()
        assert release.wait(10)
        return create(self, payload)

    monkeypatch.setattr(SqliteBuildStore, "create", slow)

    async def run():
        transport = httpx.ASGITransport(app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            saved = {}

            async def save():
                saved["res"] = await client.post(API + "/builds", json=build_payload())

            async with anyio.create_task_group() as group:
                group.start_soon(save)
                while not entered.is_set():
                    await anyio.sleep(0.01)
                try:
                    with anyio.fail_after(5):
                        assert (await client.get(API + "/livez")).json() == {"status": "ok"}
                finally:
                    release.set()
            assert saved["res"].status_code == 201

    anyio.run(run)


def test_build_reads_are_limited_apart_from_views(settings):
    client = limited(settings, read_limiter=RateLimiter(3))
    path = f"{API}/builds/" + client.post(API + "/builds", json=build_payload()).json()["id"]
    assert [client.get(path, params={"countView": "true"}).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_probes(tmp_path):
    settings = make_settings(tmp_path)

    class Offline(FakeWikiAuth):
        def service_user(self, username):
            raise AssertionError("probes must not call the wiki")

        resolve = service_user

    client = TestClient(create_app(settings, wiki_auth=Offline()))

    def ready():
        res = client.get(API + "/readyz")
        return res.status_code, [name for name, state in res.json()["checks"].items() if state != "ok"]

    def files():
        # SQLite's own coordination files may appear when a WAL database is read.
        return {path.name: path.read_bytes() for path in tmp_path.iterdir() if not path.name.endswith(("-shm", "-wal"))}

    before = files()
    assert client.get(API + "/livez").json() == {"status": "ok"}
    assert ready() == (200, ["renderer"])
    assert files() == before
    settings.STUDIO_READYZ_REQUIRE_RENDERER = True
    assert ready() == (503, ["renderer"])
    settings.STUDIO_JOBS_DIR.mkdir()
    heartbeat = settings.STUDIO_JOBS_DIR / ".renderer-heartbeat"
    heartbeat.touch()
    assert ready() == (200, [])

    for path in tmp_path.glob("s.db*"):
        path.unlink()
    assert ready() == (200, []) and not settings.db_path.exists()  # created by the first write
    settings.db_path.write_bytes(b"not a database" * 100)
    assert ready() == (503, ["database"])
    settings.db_path.unlink()
    with sqlite3.connect(settings.db_path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE t (x)")
    db.close()
    before = settings.db_path.read_bytes()
    assert ready() == (200, []) and settings.db_path.read_bytes() == before
    settings.SFFWIKI_MEDIAWIKI_API_URL = None
    assert ready() == (503, ["config"])
    assert client.get(API + "/livez").status_code == 200
    assert set(client.get(API + "/health").json()) == {
        "status", "r2Enabled", "storageBackend", "catalogSource", "cases", "parts", "savedBuilds"}


def test_only_hashed_assets_are_immutable(tmp_path):
    site = tmp_path / "dist"
    (site / "assets").mkdir(parents=True)
    (site / "models").mkdir()
    for name in ("index.html", "embed-loader.js", "assets/index-B4asGhRs.js", "assets/Panel-BjaqNj-1.css",
                 "assets/some-overview.js", "assets/plain.js", "models/T1-ABCD1234.glb"):
        (site / name).write_text("x")
    client = TestClient(create_app(make_settings(tmp_path, STUDIO_STATIC_DIR=str(site))))

    def cached(path, **headers):
        res = client.get(path, headers=headers)
        return res.status_code, "immutable" in res.headers.get("cache-control", "")

    for path in ("/assets/index-B4asGhRs.js", "/assets/Panel-BjaqNj-1.css"):
        assert cached(path) == (200, True)
    etag = client.get("/assets/index-B4asGhRs.js").headers["etag"]
    assert cached("/assets/index-B4asGhRs.js", **{"If-None-Match": etag}) == (304, True)
    assert client.get("/assets/index-B4asGhRs.js").headers["cache-control"] == "public, max-age=31536000, immutable"
    for path in ("/", "/index.html", "/embed-loader.js", "/assets/some-overview.js", "/assets/plain.js",
                 "/models/T1-ABCD1234.glb", API + "/livez"):
        assert cached(path) == (200, False), path
    assert cached("/assets/gone-B4asGhRs.js") == (404, False)
