"""WikiSessionAuth: MediaWiki userinfo parsing, cookie filtering, caching, fail-closed."""

import httpx
import pytest

from app.config import StudioSettings
from app.wiki_auth import WikiAuthUnavailable, WikiSessionAuth, parse_userinfo, wiki_cookies


def userinfo(**info):
    return {"batchcomplete": True, "query": {"userinfo": info}}


def make(responses, **settings):
    calls = []

    def get(url, params, cookies):
        calls.append((url, params, cookies))
        result = responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    now = [1000.0]
    conf = StudioSettings(_env_file=None, **{"SFFWIKI_MEDIAWIKI_API_URL": "https://sffwiki.org/api.php", **settings})
    return WikiSessionAuth(conf, get, ttl_sec=30, clock=lambda: now[0]), calls, now


COOKIE = "theme=dark; sffwiki_session=abc123; sffwikiUserID=42; sffwikiUserName=Assembler; _ga=GA1"


def test_cookie_filter():
    assert wiki_cookies(COOKIE) == {
        "sffwiki_session": "abc123",
        "sffwikiUserID": "42",
        "sffwikiUserName": "Assembler",
    }
    assert wiki_cookies("") == {}
    assert wiki_cookies("theme=dark") == {}
    assert wiki_cookies('bad cookie {json}; sffwiki_session="xyz"') == {"sffwiki_session": "xyz"}
    assert wiki_cookies("sffwiki_session=" + "a" * 9000) == {}


def test_parse_userinfo():
    assert not parse_userinfo(userinfo(id=0, name="1.2.3.4", anon=True)).authenticated
    user = parse_userinfo(userinfo(id=42, name="Assembler", groups=["*", "user", "pending"]))
    assert user.authenticated and user.user_id == 42 and user.pending and not user.can_upload
    blocked = parse_userinfo(userinfo(id=9, name="Vandal", groups=["user"], blockid=3, blockedby="Admin"))
    assert blocked.blocked and not blocked.can_upload
    ok = parse_userinfo(userinfo(id=5, name="Member", groups=["*", "user", "autoconfirmed"]))
    assert ok.can_upload and not ok.pending and not ok.blocked
    for bad in (None, [], {}, {"query": {}}, userinfo(id=5), userinfo(id=5, name="x"), userinfo(id=5, name="x", groups=[]), userinfo(id="5", name="x")):
        with pytest.raises(WikiAuthUnavailable):
            parse_userinfo(bad)


def test_resolve_queries_userinfo_and_caches():
    auth, calls, now = make([userinfo(id=42, name="Assembler", groups=["user"])] * 2)
    user = auth.resolve(COOKIE)
    assert user.username == "Assembler" and user.can_upload
    url, params, cookies = calls[0]
    assert url == "https://sffwiki.org/api.php"
    assert params == {
        "action": "query",
        "meta": "userinfo",
        "uiprop": "groups|blockinfo",
        "format": "json",
        "formatversion": "2",
    }
    assert "theme" not in cookies and cookies["sffwiki_session"] == "abc123"
    assert auth.resolve(COOKIE) is user and len(calls) == 1
    now[0] += 31
    auth.resolve(COOKIE)
    assert len(calls) == 2


def test_auth_api_url_takes_precedence():
    auth, calls, _ = make([userinfo(id=0, anon=True)], SFFWIKI_AUTH_API_URL="http://mediawiki/api.php")
    assert not auth.resolve(COOKIE).authenticated
    assert calls[0][0] == "http://mediawiki/api.php"


def test_no_wiki_cookie_skips_lookup():
    auth, calls, _ = make([])
    assert not auth.resolve("theme=dark").authenticated
    assert not auth.resolve("").authenticated
    assert calls == []


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("offline"),
        httpx.ReadTimeout("timed out"),
        httpx.HTTPStatusError("502", request=httpx.Request("GET", "http://x"), response=httpx.Response(502)),
        ValueError("invalid json"),
        {"error": {"code": "internal_api_error"}},
    ],
)
def test_fail_closed(failure):
    auth, _, _ = make([failure])
    with pytest.raises(WikiAuthUnavailable):
        auth.resolve(COOKIE)


def test_fail_closed_when_unconfigured():
    auth, calls, _ = make([], SFFWIKI_MEDIAWIKI_API_URL=None)
    with pytest.raises(WikiAuthUnavailable):
        auth.resolve(COOKIE)
    assert calls == []


def test_failures_are_not_cached():
    auth, calls, _ = make([httpx.ConnectError("x"), userinfo(id=42, name="Assembler", groups=["user"])])
    with pytest.raises(WikiAuthUnavailable):
        auth.resolve(COOKIE)
    assert auth.resolve(COOKIE).authenticated and len(calls) == 2
