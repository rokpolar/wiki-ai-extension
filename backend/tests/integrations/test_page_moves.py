"""Offline move contract: all Wiki calls are fakes; no production reads/writes."""

import asyncio
from copy import deepcopy
from pathlib import Path

import pytest
from mcp.server import MCPServer

import app.mcp_server.tools as _deps_mcp_server_tools
from app.core.config import settings
from app.integrations.mediawiki import moves
from app.integrations.mediawiki.errors import (
    WikiApiError,
    WikiPermissionError,
    WikiUnavailableError,
)
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from tests.mcp_server.test_plugin import _stub_tool_auth
from tests.support.tool_dependencies import patch_tool_dependency

TEXT = "{{GPU|사진=기존.jpg}}\n본문·SKU·출처<ref>근거</ref>\n[[분류:GPU]]"


def article(title="기존 제품", *, page_id=10, revision=70, text=TEXT):
    return {
        "title": title,
        "ns": 0,
        "pageid": page_id,
        "revisions": [{"revid": revision, "slots": {"main": {"content": text}}}],
    }


class FakeApi:
    def __init__(self):
        self.user = {"id": 3, "name": "alice", "rights": ["read", "edit", "move"]}
        self.source = article()
        self.destination = {"title": "새 제품", "ns": 0, "missing": True}
        self.after = article("새 제품", revision=71)
        self.redirect = {**article(page_id=11, revision=72), "redirect": True}
        self.resolved_id = 10
        self.resolved_to = "새 제품"
        self.posts = []
        self.gets = []
        self.tokens = []
        self.error = None
        self.verify_error = None
        self.response = {"move": {"from": "기존 제품", "to": "새 제품"}}

    def userinfo(self, *props):
        assert props == ("rights",)
        return self.user

    def token(self, kind):
        self.tokens.append(kind)
        return "fake-csrf"

    def get(self, **params):
        self.gets.append(params)
        assert params["action"] == "query"
        assert params["titles"] in {"기존 제품", "새 제품", "기존_제품", "새_제품"}
        if self.posts and self.verify_error:
            raise self.verify_error
        if params.get("redirects"):
            return {
                "query": {
                    "pages": [{"pageid": self.resolved_id}],
                    "redirects": [{"from": "기존 제품", "to": self.resolved_to}],
                }
            }
        source = params["titles"].replace("_", " ") == "기존 제품"
        page = (
            (self.redirect if source else self.after)
            if self.posts
            else (self.source if source else self.destination)
        )
        return {"query": {"pages": [deepcopy(page)]}}

    def post(self, **params):
        self.posts.append(params)
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()

    def connect(**kwargs):
        assert kwargs == {"cookies": {"session": "abc"}, "timeout": 20}
        return fake

    monkeypatch.setattr(moves, "WikiApi", connect)
    return fake


def run(**overrides):
    return moves.move_page(
        **{
            "page_title": "기존 제품",
            "new_title": "새 제품",
            "expected_page_id": 10,
            "base_revision_id": 70,
            "reason": "승인된 제목 정리",
            "wiki_cookies": {"session": "abc"},
            "wiki_username": "alice",
            **overrides,
        }
    )


def test_default_preflight_normalizes_titles_without_post_or_token(api):
    result = run(page_title="기존_제품", new_title="새_제품")
    assert result["status"] == "ready" and result["ready"]
    assert not result["moved"] and not result["verified"]
    assert result["from_title"] == "기존 제품" and result["to_title"] == "새 제품"
    assert not api.posts and not api.tokens


def test_move_is_one_asserted_post_and_verifies_identity_content_redirect(api):
    result = run(dry_run=False)
    assert result["moved"] and result["verified"] and result["redirect_created"]
    assert result["page_id"] == 10 and result["revision_id"] == 71
    assert api.tokens == ["csrf"]
    assert api.posts == [
        {
            "action": "move",
            "fromid": 10,
            "to": "새 제품",
            "reason": "승인된 제목 정리",
            "token": "fake-csrf",
            "watchlist": "nochange",
            "assert": "user",
            "assertuser": "alice",
        }
    ]
    # No edit/delete, redirect suppression, overwrite, talk/subpage or warning bypass flags.
    assert len(api.gets) == 5


@pytest.mark.parametrize(
    "user",
    [
        {"id": 0, "anon": True, "name": "alice"},
        {"id": 3, "name": "bob", "rights": ["edit", "move"]},
        {"id": 3, "name": "alice", "rights": ["edit"]},
        {"id": 3, "name": "alice", "rights": ["move"]},
    ],
)
def test_requires_live_named_account_and_both_rights(api, user):
    api.user = user
    with pytest.raises(WikiPermissionError):
        run(dry_run=False)
    assert not api.posts and not api.tokens


@pytest.mark.parametrize(
    "override",
    [
        {"expected_page_id": 9},
        {"base_revision_id": 69},
        {"expected_page_id": 0},
        {"base_revision_id": -1},
        {"reason": " "},
        {"page_title": " "},
        {"new_title": "A|B"},
        {"new_title": "A#section"},
        {"new_title": "A\nB"},
        {"new_title": "기존_제품"},
    ],
)
def test_invalid_input_or_stale_identity_never_writes(api, override):
    with pytest.raises(ValueError):
        run(dry_run=False, **override)
    assert not api.posts


@pytest.mark.parametrize(
    "side,change",
    [
        ("source", {"missing": True}),
        ("source", {"redirect": True}),
        ("source", {"ns": 2}),
        ("destination", {"ns": 10}),
        ("destination", {"missing": False, "pageid": 20}),
        ("destination", {"missing": False, "pageid": 20, "redirect": True}),
    ],
)
def test_source_and_destination_boundaries(api, side, change):
    getattr(api, side).update(change)
    with pytest.raises(ValueError):
        run(dry_run=False)
    assert not api.posts


@pytest.mark.parametrize(
    "change",
    [
        {"revisions": []},
        {"pageid": None},
        {"invalid": True},
        {"revisions": [{"revid": 70, "slots": {"main": {"texthidden": True}}}]},
    ],
)
def test_incomplete_source_read_fails_closed(api, change):
    api.source.update(change)
    with pytest.raises(WikiApiError):
        run(dry_run=False)
    assert not api.posts


@pytest.mark.parametrize("code", ["assertnameduserfailed", "permissiondenied", "blocked"])
def test_permission_changed_at_write_is_rejected(api, code):
    api.error = WikiApiError("denied", code=code)
    with pytest.raises(WikiPermissionError):
        run(dry_run=False)
    assert len(api.posts) == 1


def test_destination_created_concurrently_propagates_api_conflict(api):
    api.error = WikiApiError("exists", code="articleexists")
    with pytest.raises(WikiApiError) as caught:
        run(dry_run=False)
    assert caught.value.code == "articleexists" and len(api.posts) == 1


@pytest.mark.parametrize(
    "failure",
    [
        "timeout",
        "internal_error",
        "verify_timeout",
        "bad_response",
        "null_response",
        "id",
        "text",
        "redirect",
        "redirect_target",
    ],
)
def test_uncertain_or_unverified_move_is_never_retried_or_reported_success(api, failure):
    if failure == "timeout":
        api.error = WikiUnavailableError("timed out after write")
    elif failure == "internal_error":
        api.error = WikiApiError("failure after commit", code="internal_api_error_RuntimeException")
    elif failure == "verify_timeout":
        api.verify_error = WikiUnavailableError("unavailable after success")
    elif failure == "bad_response":
        api.response = {}
    elif failure == "null_response":
        api.response = {"move": None}
    elif failure == "id":
        api.after["pageid"] = 999
    elif failure == "text":
        api.after = article("새 제품", text="concurrent edit")
    elif failure == "redirect":
        del api.redirect["redirect"]
    else:
        api.resolved_to = "다른 문서"
    result = run(dry_run=False)
    assert result["status"] == "move_outcome_unknown"
    assert result["moved"] is None and not result["verified"] and not result["ready"]
    assert len(api.posts) == 1


def test_repeated_move_does_not_move_the_new_redirect(api):
    assert run(dry_run=False)["moved"]
    with pytest.raises(ValueError, match="리다이렉트"):
        run(dry_run=False)
    assert len(api.posts) == 1


def test_registered_tool_scope_annotations_defaults_and_no_local_db_writes(api, monkeypatch):
    _stub_tool_auth(monkeypatch)
    server = MCPServer("move-contract")
    _deps_mcp_server_tools.register_tools(server)
    tool = server._tool_manager._tools["move_wiki_page"]
    assert tool.annotations.read_only_hint is False
    assert tool.annotations.destructive_hint is True
    assert tool.annotations.idempotent_hint is False
    assert tool.parameters["properties"]["dry_run"]["default"] is True
    patch_tool_dependency(
        monkeypatch,
        "get_page_snapshot",
        lambda *args, **kwargs: PageSnapshot(
            "기존 제품", True, 70, None, TEXT, "https://wiki.test/old", 10, 0
        ),
    )
    current = server._tool_manager._tools["get_wiki_page"].fn("기존 제품")
    assert current["page_id"] == 10 and current["namespace"] == 0
    kwargs = dict(
        page_title="기존 제품",
        new_title="새 제품",
        expected_page_id=current["page_id"],
        base_revision_id=current["revision_id"],
        reason="승인된 제목 정리",
    )
    result = asyncio.run(tool.fn(**kwargs))
    assert result["status"] == "ready" and not api.posts
    result = asyncio.run(tool.fn(**kwargs, dry_run=False))
    assert result["moved"] and result["verified"]
    assert not Path(settings.PLUGIN_DB_PATH).exists()
    patch_tool_dependency(monkeypatch, "get_access_token", lambda: None)
    with pytest.raises(PermissionError, match="OAuth"):
        asyncio.run(tool.fn(**kwargs, dry_run=False))
    _stub_tool_auth(monkeypatch)
    tools.get_access_token().scopes[:] = ["wiki:read"]
    with pytest.raises(PermissionError, match="wiki:write"):
        asyncio.run(tool.fn(**kwargs, dry_run=False))
    assert len(api.posts) == 1
