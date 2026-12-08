import hashlib

import pytest

from sffwiki_rag.wiki_source import WikiSource


def public(id=1, revision=10, text="public text"):
    return {
        "pageid": id,
        "ns": 0,
        "title": "Example",
        "lastrevid": revision,
        "contentmodel": "wikitext",
        "revisions": [
            {
                "revid": revision,
                "sha1": hashlib.sha1(text.encode()).hexdigest(),
                "slots": {"main": {"content": text}},
            }
        ],
    }


def test_hidden_content_and_hidden_sha1_are_not_public(monkeypatch):
    source = WikiSource()
    for hiding in ["sha1hidden", "texthidden"]:
        page = public()
        page["revisions"][0][hiding] = True
        assert not source.metadata(page)["public"]
        monkeypatch.setattr(
            source,
            "request",
            lambda response_page=page, **kwargs: {"query": {"pages": [response_page]}},
        )
        assert source.pages([1]) == {1: None}
    source.close()


def test_missing_page_is_confirmed_but_omitted_id_is_an_error(monkeypatch):
    source = WikiSource()
    monkeypatch.setattr(
        source,
        "request",
        lambda **kwargs: {"query": {"pages": [{"pageid": 1, "missing": True}]}},
    )
    assert source.pages([1]) == {1: None}
    monkeypatch.setattr(source, "request", lambda **kwargs: {"query": {"pages": []}})
    with pytest.raises(ValueError, match="omitted"):
        source.pages([1])
    source.close()


def test_latest_identity_and_body_hash_must_match(monkeypatch):
    source = WikiSource()
    page = public()
    page["lastrevid"] = 11
    assert not source.metadata(page)["public"]
    page["lastrevid"] = 10
    page["revisions"][0]["slots"]["main"]["content"] = "tampered"
    monkeypatch.setattr(
        source,
        "request",
        lambda response_page=page, **kwargs: {"query": {"pages": [response_page]}},
    )
    with pytest.raises(ValueError, match="hash mismatch"):
        source.pages([1])
    source.close()


def test_inventory_requires_complete_terminating_pagination(monkeypatch):
    source = WikiSource()
    data = {
        "curtimestamp": "2026-12-02T00:00:00Z",
        "query": {"pages": [public()]},
        "continue": {"gapcontinue": "same"},
    }
    monkeypatch.setattr(source, "request", lambda **kwargs: data)
    with pytest.raises(ValueError, match="cycle"):
        source.inventory()
    monkeypatch.setattr(
        source, "request", lambda **kwargs: {"curtimestamp": data["curtimestamp"]}
    )
    with pytest.raises(ValueError, match="incomplete"):
        source.inventory()
    source.close()


def test_anonymous_auth_removes_cookie_and_authorization_headers():
    import requests

    from sffwiki_rag.wiki_source import AnonymousAuth

    prepared = requests.Request(
        "GET",
        "https://example.invalid",
        headers={"Authorization": "private", "Cookie": "private"},
        auth=AnonymousAuth(),
    ).prepare()
    assert "Authorization" not in prepared.headers and "Cookie" not in prepared.headers


def test_recent_changes_preserves_window_and_deduplicates_across_continuation(
    monkeypatch,
):
    from sffwiki_rag.wiki_source import timestamp

    source = WikiSource()
    start = timestamp("2026-12-02T00:00:00Z")
    end = start + 60
    event = {
        "rcid": 18,
        "pageid": 1,
        "ns": 0,
        "type": "edit",
        "timestamp": "2026-12-02T00:00:12Z",
    }
    log = {
        "rcid": 23,
        "pageid": 0,
        "ns": 6,
        "type": "log",
        "timestamp": "2026-12-02T00:00:32Z",
    }
    now = "2026-12-02T00:01:04Z"
    trail = {"continue": "-||", "rccontinue": "fixture"}
    replies = iter(
        [
            {
                "curtimestamp": now,
                "query": {"recentchanges": [event]},
                "continue": trail,
            },
            {
                "curtimestamp": now,
                "query": {"recentchanges": [log, event]},
                "batchcomplete": True,
            },
        ]
    )
    params = []

    def send(**kwargs):
        params.append(kwargs)
        return next(replies)

    monkeypatch.setattr(source, "request", send)
    try:
        observed = source.recent_changes(start, end)
    finally:
        source.close()
    assert [(e.id, e.pageid, e.needs_full) for e in observed] == [
        (18, 1, False),
        (23, None, True),
    ]
    assert params[0]["rcstart"] == params[1]["rcstart"] == "2026-12-02T00:00:00Z"
    assert params[0]["rcend"] == params[1]["rcend"] == "2026-12-02T00:01:00Z"
    assert params[1]["rccontinue"] == "fixture"


def test_recent_changes_rejects_partial_window_or_clock_skew(monkeypatch):
    from sffwiki_rag.wiki_source import timestamp

    source = WikiSource()
    start = timestamp("2026-12-02T00:00:00Z")
    end = start + 30
    data = {"curtimestamp": "2026-12-02T00:00:30Z", "query": {"recentchanges": []}}
    monkeypatch.setattr(source, "request", lambda **options: data)
    try:
        with pytest.raises(ValueError, match="incomplete"):
            source.recent_changes(start, end)
        data["curtimestamp"] = "2026-12-02T00:00:29Z"
        with pytest.raises(ValueError, match="source clock"):
            source.recent_changes(start, end)
    finally:
        source.close()
