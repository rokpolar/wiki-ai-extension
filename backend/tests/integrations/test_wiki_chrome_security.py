"""Wiki header: which cookies go where, and which URLs survive."""

from unittest.mock import MagicMock

import pytest

from app.integrations.mediawiki import chrome


def configure(monkeypatch, internal, public):
    monkeypatch.setattr("app.core.config.settings.MW_SITE_URL", internal)
    monkeypatch.setattr("app.core.config.settings.MW_PUBLIC_URL", public)


def serve(monkeypatch, *responses):
    session = MagicMock()
    session.cookies = {}
    session.get.side_effect = list(responses)
    monkeypatch.setattr(chrome, "build_session", lambda: session)
    return session


def page(html):
    return MagicMock(
        status_code=200, text=f'<div class="vector-header-container">{html}</div>', headers={}
    )


def moved(location):
    return MagicMock(status_code=302, headers={"Location": location})


def urls(session):
    return [call.args[0] for call in session.get.call_args_list]


def test_own_login_and_oauth_cookies_are_never_forwarded():
    wiki = {"sffwiki_session": "a", "sffwikiUserID": "3", "sffwikiToken": "t", "mwuser-x": "1"}
    own = {
        "ai_extension_session": "x",
        "ai_extension_login": "x",
        "sffwiki_oauth_login": "x",
        "sffwiki_oauth_session": "x",
        "sffwiki_oauth_token": "x",
        "AI_Extension_session": "x",
    }
    assert chrome.wiki_session_cookies({**wiki, **own, "_ga": "x"}) == wiki


@pytest.mark.parametrize("scheme", ["javascript", "data", "vbscript"])
@pytest.mark.parametrize("control", ["\t", "\n", "\r", "\x00", "\x01", "\x1f", "\x7f", "&#9;"])
def test_control_characters_cannot_hide_a_dangerous_scheme(scheme, control):
    broken = scheme[:3] + control + scheme[3:]
    for value in (f"{broken}:alert(1)", f"{control} {scheme}:alert(1)", f"{scheme}{control}:x"):
        html = chrome.sanitize_header_html(f'<a href="{value}">x</a><img src="{value}">')
        assert "href" not in html and "src" not in html


def test_ordinary_links_survive():
    html = '<a href="/index.php?title=javascript:x">a</a><a href="https://e.test/data:x">b</a>'
    assert chrome.sanitize_header_html(html) == html


def test_header_is_fetched_internally_and_linked_publicly(monkeypatch):
    configure(monkeypatch, "http://wiki/w/", "http://127.0.0.1:49330/")
    session = serve(
        monkeypatch,
        page(
            '<a href="http://wiki/w/index.php">a</a><a href="//wiki:80/x">b</a>'
            '<a href="/w/c">c</a><a href="http://wikipedia.test/w/">d</a>'
        ),
    )
    html = chrome.fetch_wiki_header_html({"wiki_session": "s"})
    assert urls(session) == ["http://wiki/w/index.php"]
    assert session.get.call_args.kwargs["allow_redirects"] is False
    assert 'href="http://127.0.0.1:49330/index.php"' in html
    assert 'href="http://127.0.0.1:49330/x"' in html
    assert 'href="/w/c"' in html and 'href="http://wikipedia.test/w/"' in html
    session.close.assert_called_once()


def test_public_https_is_used_when_the_internal_url_is_http(monkeypatch):
    configure(monkeypatch, "http://sffwiki/", "https://sffwiki.org/")
    session = serve(monkeypatch, page("x"))
    assert chrome.fetch_wiki_header_html({"sffwiki_session": "s"})
    assert urls(session) == ["https://sffwiki.org/index.php"]


@pytest.mark.parametrize(
    "target", ["https://evil.test/", "https://wiki.test/", "http://wiki.test:8080/", "//evil.test/"]
)
def test_cookies_never_follow_a_redirect_to_another_origin(monkeypatch, target):
    configure(monkeypatch, "http://wiki.test/", "http://wiki.test/")
    session = serve(monkeypatch, moved(target), page("x"))
    assert chrome.fetch_wiki_header_html({"wiki_session": "s"}) == ""
    assert urls(session) == ["http://wiki.test/index.php"]


def test_same_origin_redirects_are_followed_a_few_times(monkeypatch):
    configure(monkeypatch, "http://wiki.test/", "http://wiki.test/")
    session = serve(monkeypatch, moved("/index.php/Special:BlankPage"), page("ok"))
    assert "ok" in chrome.fetch_wiki_header_html({})
    assert urls(session)[1] == "http://wiki.test/index.php/Special:BlankPage"
    assert session.get.call_args.kwargs["params"] is None
    session = serve(monkeypatch, *[moved("/loop")] * 9)
    assert chrome.fetch_wiki_header_html({}) == ""
    assert session.get.call_count == 4


def test_unconfigured_wiki_has_no_header(monkeypatch):
    configure(monkeypatch, "", "")
    assert chrome.fetch_wiki_header_html({}) == ""
