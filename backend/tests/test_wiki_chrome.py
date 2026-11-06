"""위키 Vector 헤더 테스트 — 추출, 쿠키 전달, 위험한 HTML 제거."""

from unittest.mock import MagicMock

import requests

from app.integrations.mediawiki import chrome

SAMPLE_WIKI_HTML = """
<html><body>
<div class="vector-header-container">
  <header class="vector-header mw-header">
    <div class="vector-header-start"><a href="/">sffwiki</a></div>
    <form id="searchform" action="/index.php"><input id="searchInput" name="search"></form>
    <script>alert(1)</script>
  </header>
</div>
<div id="content">본문</div>
</body></html>
"""


def _fake_session(monkeypatch, response=None, error=None):
    session = MagicMock()
    session.cookies = {}
    if error:
        session.get.side_effect = error
    else:
        session.get.return_value = response
    monkeypatch.setattr(chrome, "build_session", lambda: session)
    return session


def test_fetches_header_with_wiki_cookies_only(monkeypatch):
    session = _fake_session(monkeypatch, MagicMock(text=SAMPLE_WIKI_HTML))
    captured = {}
    session.cookies = MagicMock()
    session.cookies.update.side_effect = captured.update

    html = chrome.fetch_wiki_header_html(
        {"sffwiki_session": "s", "ai_extension_session": "ours", "sffwikiUserID": "3", "_ga": "x"}
    )

    assert 'class="vector-header-container"' in html
    assert "본문" not in html
    assert "<script" not in html
    assert 'id="ai-extension-wiki-searchform"' in html
    assert 'id="ai-extension-wiki-searchInput"' in html
    assert captured == {"sffwiki_session": "s", "sffwikiUserID": "3"}
    assert session.get.call_args.args[0] == "https://wiki.test/w/index.php"
    assert session.get.call_args.kwargs["params"] == chrome.HEADER_PAGE_PARAMS


def test_returns_empty_when_wiki_is_down(monkeypatch):
    _fake_session(monkeypatch, error=requests.ConnectionError("down"))
    assert chrome.fetch_wiki_header_html({}) == ""


def test_returns_empty_when_markup_changes(monkeypatch):
    _fake_session(monkeypatch, MagicMock(text="<html><body>no header</body></html>"))
    assert chrome.fetch_wiki_header_html({}) == ""


def test_sanitize_strips_scripts_handlers_and_js_urls():
    html = chrome.sanitize_header_html(
        '<div onclick="alert(1)"><a href="javascript:alert(1)">x</a>'
        '<a href=" data:text/html,x">y</a><img src="/a.png" onerror="x">'
        "<iframe src=/x></iframe><style>body{}</style><script>alert(1)</script></div>"
    )
    lowered = html.lower()
    for bad in ("script", "onclick", "onerror", "javascript:", "data:", "iframe", "<style"):
        assert bad not in lowered
    assert ">x<" in html
    assert 'src="/a.png"' in html


def test_header_endpoint_is_public_and_not_cached(client, monkeypatch):
    monkeypatch.setattr(
        "app.api.wiki_chrome.fetch_wiki_header_html", lambda cookies: "<div>h</div>"
    )
    response = client.get("/api/wiki-chrome/header")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["html"] == "<div>h</div>"
    assert body["wiki_origin"] == "https://wiki.test/w"
    assert body["style_href"].startswith("https://wiki.test/w/load.php?")
