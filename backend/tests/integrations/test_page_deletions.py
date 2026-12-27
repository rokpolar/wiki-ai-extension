"""Deletion runs against fakes only; conftest blocks all actual HTTP requests."""

import asyncio
import hashlib
import sqlite3
from copy import deepcopy
from pathlib import Path

import pytest
from mcp.server import MCPServer

import app.mcp_server.tools as _deps_mcp_server_tools
from app.core.config import settings
from app.integrations.mediawiki import deletions
from app.integrations.mediawiki.errors import (
    WikiApiError,
    WikiPermissionError,
    WikiUnavailableError,
)
from app.mcp_server import context as tools
from tests.support.fake_wiki import make_integrations_page_deletions_fakeapi
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth
from tests.support.tool_dependencies import patch_tool_dependency

FakeApi = make_integrations_page_deletions_fakeapi(deepcopy)


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()

    def connect(**kwargs):
        assert kwargs == {"cookies": {"session": "abc"}, "timeout": 20}
        return fake

    monkeypatch.setattr(deletions, "WikiApi", connect)
    return fake


def run(**overrides):
    return deletions.delete_page(
        **{
            "page_title": "삭제 검토 문서",
            "expected_page_id": 10,
            "base_revision_id": 70,
            "reason": "사용자가 승인한 삭제",
            "wiki_cookies": {"session": "abc"},
            "wiki_username": "alice",
            **overrides,
        }
    )


def test_default_dry_run_normalizes_and_never_posts_or_fetches_csrf(api):
    result = run(page_title="삭제_검토_문서")
    assert result["status"] == "ready" and result["ready"]
    assert result["page_title"] == "삭제 검토 문서"
    assert not result["deleted"] and not result["verified"]
    assert not api.posts and not api.tokens


def test_delete_uses_only_asserted_pageid_and_verifies_missing_title_and_id(api):
    result = run(dry_run=False)
    assert result["deleted"] and result["verified"] and result["log_id"] == 123
    assert result["status"] == "deleted" and not result["ready"]
    assert result["content_sha256"] == hashlib.sha256("기존 본문, 출처".encode()).hexdigest()
    assert api.tokens == ["csrf"]
    assert api.posts == [
        {
            "action": "delete",
            "pageid": 10,
            "reason": "사용자가 승인한 삭제",
            "token": "fake-csrf",
            "watchlist": "nochange",
            "assert": "user",
            "assertuser": "alice",
        }
    ]
    assert len(api.gets) == 3
    assert api.gets[-1] == {"action": "query", "pageids": 10, "prop": "info"}


def test_redirect_deletes_only_its_own_page_id_without_resolving_target(api):
    api.source["redirect"] = True
    api.source["revisions"][0]["slots"]["main"]["content"] = "#REDIRECT [[유지할 문서]]"
    result = run(dry_run=False)
    assert result["is_redirect"] and result["deleted"]
    assert api.posts[0]["pageid"] == 10
    assert all("redirects" not in query for query in api.gets)


@pytest.mark.parametrize(
    "user",
    [
        {"id": 0, "anon": True, "name": "alice"},
        {"id": 3, "name": "bob", "rights": ["delete"]},
        {"id": 3, "name": "alice", "rights": ["edit", "move"]},
    ],
)
def test_live_named_user_and_delete_right_are_required(api, user):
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
        {"page_title": "A|B"},
        {"page_title": "A#section"},
        {"page_title": "A\nB"},
    ],
)
def test_invalid_or_stale_request_never_deletes(api, override):
    with pytest.raises(ValueError):
        run(dry_run=False, **override)
    assert not api.posts


@pytest.mark.parametrize(
    "change",
    [
        {"missing": True},
        {"ns": 6},
        {"ns": 1},
        {"ns": 10},
        {"invalid": True},
    ],
)
def test_missing_invalid_file_talk_template_titles_never_delete(api, change):
    api.source.update(change)
    with pytest.raises(ValueError):
        run(dry_run=False)
    assert not api.posts


@pytest.mark.parametrize(
    "change",
    [
        {"pageid": None},
        {"revisions": []},
        {"revisions": [{"revid": 70, "slots": {"main": {"texthidden": True}}}]},
    ],
)
def test_unreadable_source_is_not_a_deletion_candidate(api, change):
    api.source.update(change)
    with pytest.raises(WikiApiError, match="확인하지 못했습니다"):
        run(dry_run=False)
    assert not api.posts


def test_incomplete_preflight_never_means_missing(api):
    api.incomplete = True
    with pytest.raises(WikiApiError, match="불완전"):
        run(dry_run=False)
    assert not api.posts


@pytest.mark.parametrize("code", ["assertnameduserfailed", "permissiondenied", "blocked"])
def test_permission_changes_at_delete_are_rejected(api, code):
    api.error = WikiApiError("denied", code=code)
    with pytest.raises(WikiPermissionError):
        run(dry_run=False)
    assert len(api.posts) == 1


def test_definitive_api_rejection_is_not_retried(api):
    api.error = WikiApiError("missing", code="missingtitle")
    with pytest.raises(WikiApiError) as caught:
        run(dry_run=False)
    assert caught.value.code == "missingtitle" and len(api.posts) == 1


@pytest.mark.parametrize(
    "failure",
    [
        "timeout",
        "internal_error",
        "verify_timeout",
        "null_response",
        "wrong_title",
        "no_log",
        "title_exists",
        "id_exists",
        "wrong_id",
        "incomplete_verification",
    ],
)
def test_uncertain_deletes_never_claim_success_or_retry(api, failure):
    if failure == "timeout":
        api.error = WikiUnavailableError("timed out after delete")
    elif failure == "internal_error":
        api.error = WikiApiError("failure after commit", code="internal_api_error_RuntimeException")
    elif failure == "verify_timeout":
        api.verify_error = WikiUnavailableError("read failed after delete")
    elif failure == "null_response":
        api.response = {"delete": None}
    elif failure == "wrong_title":
        api.response["delete"]["title"] = "동시에 이동된 제목"
    elif failure == "no_log":
        api.response["delete"]["logid"] = 0
    elif failure == "title_exists":
        api.after = {**api.source, "pageid": 999}  # concurrent recreation
    elif failure == "id_exists":
        api.by_id = {"pageid": 10, "title": "동시에 이동된 제목"}
    elif failure == "wrong_id":
        api.by_id["pageid"] = 999
    else:

        def post_then_incomplete(**params):
            api.posts.append(params)
            api.incomplete = True
            return api.response

        api.post = post_then_incomplete
    result = run(dry_run=False)
    assert result["status"] == "delete_outcome_unknown" and result["deleted"] is None
    assert not result["verified"] and not result["ready"] and len(api.posts) == 1
    if failure in {
        "verify_timeout",
        "title_exists",
        "id_exists",
        "wrong_id",
        "incomplete_verification",
    }:
        assert result["log_id"] == 123


def test_retry_after_deletion_never_posts_again(api):
    assert run(dry_run=False)["deleted"]
    with pytest.raises(ValueError, match="존재하지 않습니다"):
        run(dry_run=False)
    assert len(api.posts) == 1


def test_old_request_cannot_delete_recreated_page(api):
    api.source["pageid"] = 999
    with pytest.raises(ValueError, match="삭제 충돌"):
        run(dry_run=False)
    assert not api.posts


def test_registered_scope_annotation_and_existing_local_history_preserved(api, monkeypatch):
    _stub_tool_auth(monkeypatch)
    server = MCPServer("delete-contract")
    _deps_mcp_server_tools.register_tools(server)
    tool = tool_definition(server, "delete_wiki_page")
    assert not tool.annotations.read_only_hint and tool.annotations.destructive_hint
    assert not tool.annotations.idempotent_hint
    assert tool.parameters["properties"]["dry_run"]["default"] is True
    db = Path(settings.PLUGIN_DB_PATH)
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE preserved_history (id INTEGER PRIMARY KEY, payload TEXT)")
        conn.execute("INSERT INTO preserved_history VALUES (1, 'legacy receipt and Record')")
    before = db.read_bytes()
    kwargs = dict(
        page_title="삭제 검토 문서", expected_page_id=10, base_revision_id=70, reason="승인된 삭제"
    )
    result = asyncio.run(tool.fn(**kwargs))
    assert result["status"] == "ready" and not api.posts
    assert asyncio.run(tool.fn(**kwargs, dry_run=False))["deleted"]
    assert db.read_bytes() == before
    patch_tool_dependency(monkeypatch, "get_access_token", lambda: None)
    refused = asyncio.run(tool.fn(**kwargs, dry_run=False))
    assert refused["ok"] is False and refused["error_code"] == "permission_denied"
    assert "OAuth" in refused["message"]
    _stub_tool_auth(monkeypatch)
    tools.get_access_token().scopes[:] = ["wiki:read"]
    refused = asyncio.run(tool.fn(**kwargs, dry_run=False))
    assert refused["ok"] is False and refused["error_code"] == "permission_denied"
    assert "wiki:write" in refused["message"]
    assert len(api.posts) == 1 and db.read_bytes() == before


@pytest.fixture
def catalog_delete(api, monkeypatch):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "fixture")
    phases = []

    def post(path, headers, *, json):
        assert path == "/models/my-case/catalog-deletion"
        assert headers["X-Studio-Service-Token"] == "fixture"
        assert json["wikiTitle"] == "삭제 검토 문서" and json["pageId"] == 10
        assert json["expectedRevision"] == 2
        phases.append(json["phase"])
        if getattr(api, "lost_phase", None) == json["phase"]:
            return {"error": "studio_outcome_unknown"}
        return {"partId": "my-case", "operationId": json["operationId"], "phase": json["phase"]}

    monkeypatch.setattr(studio, "_post", post)
    server = MCPServer("combined-delete")
    _deps_mcp_server_tools.register_tools(server)
    fn = tool_definition(server, "delete_wiki_page").fn

    def invoke(**overrides):
        kwargs = dict(
            page_title="삭제 검토 문서",
            expected_page_id=10,
            base_revision_id=70,
            reason="삭제",
            catalog_part_id="my-case",
            expected_model_revision=2,
        )
        return asyncio.run(fn(**{**kwargs, **overrides}))

    return invoke, phases


def test_combined_preview_then_delete(api, catalog_delete):
    invoke, phases = catalog_delete
    assert invoke()["ready"] and phases == ["check"] and not api.posts
    result = invoke(dry_run=False)
    assert result["catalog_removed"] and result["verified"] and result["deleted"]
    assert phases == ["check", "stage", "commit"] and len(api.posts) == 1


def test_combined_guards_never_fall_through_to_page_only(api, catalog_delete):
    invoke, phases = catalog_delete
    for field in ("catalog_part_id", "expected_model_revision"):
        assert invoke(**{field: None}, dry_run=False)["error_code"] == "invalid_request"
    api.source["redirect"] = True
    assert invoke(dry_run=False)["error_code"] == "invalid_request"
    api.user["rights"] = []
    assert invoke(dry_run=False)["error_code"]
    assert not phases and not api.posts


@pytest.mark.parametrize("lost", ["stage", "commit"])
def test_combined_catalog_result_unknown(api, catalog_delete, lost):
    invoke, phases = catalog_delete
    api.lost_phase = lost
    result = invoke(dry_run=False)
    assert result["catalog_phase"] == lost and result["catalog_operation"]["operationId"]
    assert result["verified"] is False and len(api.posts) == int(lost == "commit")


def test_combined_definite_refusal_restores(api, catalog_delete):
    invoke, phases = catalog_delete
    api.error = WikiApiError("missing", code="missingtitle")
    assert invoke(dry_run=False)["catalog_removed"] is False
    assert phases == ["stage", "restore"]


def test_combined_timeout_does_not_restore(api, catalog_delete):
    invoke, phases = catalog_delete
    api.error = WikiUnavailableError("lost")
    result = invoke(dry_run=False)
    assert result["catalog_phase"] == "staged" and result["deleted"] is None
    assert phases == ["stage"]


def test_combined_wrong_model_never_deletes_wiki(api, catalog_delete, monkeypatch):
    from app.mcp_server.tools import studio

    invoke, _ = catalog_delete
    monkeypatch.setattr(
        studio, "_post", lambda *args, **kwargs: {"error": "studio_request_failed", "status": 409}
    )
    result = invoke(dry_run=False)
    assert result["error_code"] == "catalog_deletion_refused"
    assert "catalog_operation" not in result and not api.posts
