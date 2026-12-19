"""Security, refresh-flood, cookie-amplification, and memory-bound abuse tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import StudioSettings
from app.main import _is_trusted_proxy, create_app
from app.storage import RateLimiter, SqliteBuildStore
from app.wiki_auth import WikiSessionAuth


def _make_client(tmp_path, **kwargs):
    settings = StudioSettings(
        STUDIO_DB_PATH=str(tmp_path / "studio.db"),
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "submissions"),
        SFFWIKI_MEDIAWIKI_API_URL="https://sffwiki.org/api.php",
        STUDIO_REQUIRE_AUTH=True,
    )
    app = create_app(
        settings=settings,
        store=SqliteBuildStore(tmp_path / "studio.db"),
        **kwargs,
    )
    return TestClient(app)


def test_rate_limiter_enforces_hard_max_keys_under_distributed_ip_flood():
    now = [100.0]
    limiter = RateLimiter(limit_per_min=10, clock=lambda: now[0], max_keys=32)
    for i in range(250):
        assert limiter.check(f"198.51.100.{i}") is None
        now[0] += 0.01
    assert len(limiter._hits) <= 32


def test_refresh_flood_throttles_read_and_compatibility_endpoints(tmp_path):
    client = _make_client(tmp_path, read_limiter=RateLimiter(5))
    for _ in range(5):
        assert client.get("/api/studio/catalog").status_code == 200
    r = client.get("/api/studio/catalog")
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1

    # Shared read_limiter also caps submissions list and asset-by-page bursts from same IP.
    assert client.get("/api/studio/submissions").status_code == 429
    assert client.get("/api/studio/asset-by-page", params={"title": "FormD T1 V2.1"}).status_code == 429
    assert client.get("/api/studio/available-models").status_code == 429


def test_random_cookie_amplification_on_me_is_throttled_while_cached_user_passes(tmp_path):
    upstream_calls = []

    def fake_get(url, params, cookies):
        upstream_calls.append(cookies)
        if cookies.get("sffwiki_session") == "valid-session":
            return {
                "query": {
                    "userinfo": {
                        "id": 42,
                        "name": "VerifiedBuilder",
                        "groups": ["*", "user"],
                    }
                }
            }
        return {"query": {"userinfo": {"id": 0, "anon": True, "groups": ["*"]}}}

    settings = StudioSettings(
        STUDIO_DB_PATH=str(tmp_path / "studio.db"),
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "submissions"),
        SFFWIKI_MEDIAWIKI_API_URL="https://sffwiki.org/api.php",
        STUDIO_REQUIRE_AUTH=True,
    )
    auth = WikiSessionAuth(settings, http_get=fake_get, ttl_sec=30.0)
    client = TestClient(
        create_app(
            settings=settings,
            store=SqliteBuildStore(tmp_path / "studio.db"),
            wiki_auth=auth,
            auth_miss_limiter=RateLimiter(3),
        )
    )

    # Legitimate logged-in user refreshing 10 times hits cache (1 upstream call, never 429).
    for _ in range(10):
        res = client.get("/api/studio/me", headers={"Cookie": "sffwiki_session=valid-session"})
        assert res.status_code == 200
        assert res.json()["username"] == "VerifiedBuilder"
    assert len(upstream_calls) == 1

    # Attacker rotating random cookies hits auth_miss_limiter after 2 more misses (1 + 2 = 3).
    assert client.get("/api/studio/me", headers={"Cookie": "sffwiki_session=fake-1"}).status_code == 200
    assert client.get("/api/studio/me", headers={"Cookie": "sffwiki_session=fake-2"}).status_code == 200
    blocked = client.get("/api/studio/me", headers={"Cookie": "sffwiki_session=fake-3"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert len(upstream_calls) == 3


def test_untrusted_proxy_cannot_spoof_x_real_ip():
    assert _is_trusted_proxy("127.0.0.1") is True
    assert _is_trusted_proxy("::1") is True
    assert _is_trusted_proxy("172.18.0.1") is True
    assert _is_trusted_proxy("172.18.0.5") is False
    assert _is_trusted_proxy("203.0.113.10") is False


def test_oversized_build_payload_rejected_413(tmp_path):
    client = _make_client(tmp_path)
    huge = "{" + '"x":"' + ("a" * 70_000) + '"}'
    res = client.post("/api/studio/builds", content=huge, headers={"Content-Type": "application/json"})
    assert res.status_code == 413


def test_upload_guard_enforces_limits_under_root_path():
    from starlette.responses import PlainTextResponse

    from app.main import UploadGuard

    async def inner(scope, receive, send):
        while (await receive()).get("more_body"):
            pass
        await PlainTextResponse("ok")(scope, receive, send)

    guard = UploadGuard(inner, limiter=RateLimiter(1), max_bytes=10)
    client = TestClient(guard, root_path="/build-studio")
    url = "/build-studio/api/studio/submissions"
    assert client.post(url, content=b"x" * 600_000).status_code == 413
    assert client.post(url, content=b"x").status_code == 429

    # root_path="/" must normalize to "" and never strip the leading slash.
    guard = UploadGuard(inner, limiter=RateLimiter(1), max_bytes=10)
    client = TestClient(guard, root_path="/")
    url = "/api/studio/submissions"
    assert client.post(url, content=b"x" * 600_000).status_code == 413
    assert client.post(url, content=b"x").status_code == 429
