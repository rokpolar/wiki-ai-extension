"""Public contracts and active/archive boundaries for the MCP cleanup."""

import asyncio
import hashlib
import json
import multiprocessing
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest
from mcp.server import MCPServer

from app.core.config import settings
from app.integrations.http import FetchResult
from app.plugin import draft_listing, publication_store, store, tools
from app.sources import product
from app.storage import pipeline
from app.storage.admin_logs import append_admin_log
from tests.test_draft_listing import copy_draft
from tests.test_draft_publication import PRINCIPAL, approved, prepared
from tests.test_plugin import _stub_tool_auth


def test_live_mcp_contracts_match_reviewed_snapshot():
    mcp = MCPServer("contracts")
    tools.register_tools(mcp)
    expected = json.loads((Path(__file__).parent / "fixtures/mcp_contracts.json").read_text())
    actual = {}
    for name, tool in mcp._tool_manager._tools.items():
        payload = {
            "description": tool.description,
            "parameters": tool.parameters,
            "annotations": tool.annotations.model_dump() if tool.annotations else None,
        }
        actual[name] = hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
    assert actual == expected
    assert {tool.name for tool in asyncio.run(mcp.list_tools())} == set(expected)


def test_registered_compatibility_creation_keeps_event_loop_responsive(monkeypatch):
    import threading
    import time

    server = MCPServer("slow-source")
    tools.register_tools(server)
    thread_ids = {}
    monkeypatch.setattr(
        tools, "_write_session", lambda: tools.WikiSession(username="alice", wiki_cookies={})
    )
    monkeypatch.setattr(tools, "_allowed_template", lambda value: value)

    def slow_read(template):
        thread_ids["reader"] = threading.get_ident()
        time.sleep(0.1)
        return {"params": {}}

    monkeypatch.setattr(tools, "get_template_data", slow_read)
    monkeypatch.setattr(tools, "validate_draft", lambda *a, **kw: {"ok": False})

    async def execute():
        thread_ids["event_loop"] = threading.get_ident()
        started = time.monotonic()

        async def heartbeat():
            await asyncio.sleep(0.005)
            return time.monotonic() - started

        timer = asyncio.create_task(heartbeat())
        result = await server._tool_manager._tools["create_wiki_page"].run(
            {
                "page_title": "Fixture",
                "template_name": "CPU",
                "fields": {},
                "body_wikitext": "Fixture",
            },
            context=None,
        )
        return result, await timer

    result, delay = asyncio.run(execute())
    assert result["saved"] is False and delay < 0.08
    assert thread_ids["reader"] != thread_ids["event_loop"]


@pytest.mark.parametrize(
    "path",
    [
        "generate",
        "append",
        "dcimport",
        "drafts",
        "drafts/old",
        "tasks/old",
        "templates",
        "pages",
        "limits",
        "admin/queue/jobs",
        "admin/dashboard/stats",
        "admin/dashboard/jobs",
    ],
)
def test_retired_apis_never_dispatch_or_delete(client, fake_redis, path):
    fake_redis.set("preserved", "value")
    for method in (client.get, client.post, client.delete):
        response = method("/api/" + path)
        assert response.status_code == 410
        assert response.json()["code"] == "FEATURE_ARCHIVED"
    assert fake_redis.get("preserved") == "value"


def test_registration_logs_remain_read_only_and_protected(request, client):
    append_admin_log("승인 완료", source="auto_approval", step="approved")
    assert client.get("/api/admin/dashboard/logs").status_code == 401
    user_client = request.getfixturevalue("user_client")
    assert user_client.get("/api/admin/dashboard/logs").status_code == 403
    admin_client = request.getfixturevalue("admin_client")
    response = admin_client.get("/api/admin/dashboard/logs?source=auto_approval")
    assert response.status_code == 200
    assert response.json()["items"][0]["message"] == "승인 완료"
    assert client.get("/health").json()["redis"] == "ok"


def test_active_apps_and_workers_do_not_import_archived_code():
    script = """
import sys
import app.main, app.plugin.main
from app.celery_app import celery_app
celery_app.loader.import_default_modules()
assert celery_app.conf.include == ['app.registration.tasks', 'app.sources.tasks']
assert not any(n.startswith(('app.ai', 'app.tasks', 'app.services.jobs', 'archive')) for n in sys.modules)
assert 'OPENROUTER_API_KEY' not in app.main.settings.model_fields
"""
    subprocess.run([sys.executable, "-c", script], check=True, capture_output=True)


def _claim_in_process(path, draft, approval):
    settings.PLUGIN_DB_PATH = path
    attempt, taken = publication_store.claim(draft, PRINCIPAL, approval)
    return attempt["attempt_id"], taken


def test_separate_processes_claim_one_publication(monkeypatch):
    _, draft = prepared(monkeypatch)
    approval = approved(draft)
    with ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        futures = [
            pool.submit(_claim_in_process, settings.PLUGIN_DB_PATH, draft, approval)
            for _ in range(3)
        ]
        results = [future.result(timeout=30) for future in futures]
    assert len({row[0] for row in results}) == 1
    assert sum(row[1] for row in results) == 1


def _consume_in_process(path):
    settings.PLUGIN_DB_PATH = path
    return store.consume_preapproval("alice", source="publish:new", namespace=0, count=1)


def test_separate_processes_cannot_exceed_preapproval_budget():
    store.create_preapproval(
        "alice", scope={"sources": ["publish:new"], "namespaces": [0]}, max_files=1, ttl_sec=60
    )
    with ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        results = list(pool.map(_consume_in_process, [settings.PLUGIN_DB_PATH] * 3))
    assert sum(result is not None for result in results) == 1


def test_initialized_database_is_not_migrated_on_each_read(monkeypatch):
    calls = []
    original = pipeline.initialize

    def counted(conn):
        calls.append(1)
        return original(conn)

    monkeypatch.setattr(pipeline, "initialize", counted)
    for _ in range(5):
        store.get_product_record("absent", "alice")
    assert len(calls) == 1


def test_actual_product_tools_reject_empty_danawa_but_keep_partial_data(monkeypatch):
    _stub_tool_auth(monkeypatch)
    mcp = MCPServer("actual-product-path")
    tools.register_tools(mcp)

    def fetch(url):
        html = (
            '<h2 class="prod_tit">Verified model</h2>'
            if url.endswith("partial")
            else "<html></html>"
        )
        return FetchResult(url, 200, {}, html.encode())

    monkeypatch.setattr(product, "fetch", fetch)

    def fn(name):
        return mcp._tool_manager._tools[name].fn

    empty = fn("fetch_product_source")("https://prod.danawa.com/empty")
    assert empty["success"] is False and empty["error_type"] == "invalid_content"
    partial = fn("fetch_product_source")("https://prod.danawa.com/partial")
    assert partial["success"] and partial["product_name"] == "Verified model"
    mapped = fn("extract_product_for_template")("https://prod.danawa.com/partial", "GPU")
    assert mapped["fields"]["이름"] == "Verified model"
    batch = fn("bulk_extract_products")(
        [{"url": "https://prod.danawa.com/empty"}, {"url": "https://prod.danawa.com/partial"}]
    )
    assert len(batch["failed"]) == 1 and len(batch["success"]) == 1


@pytest.mark.parametrize("draft_count", [1, 20, 100])
def test_draft_listing_uses_one_sqlite_connection(monkeypatch, draft_count):
    _, base = prepared(monkeypatch)
    for number in range(draft_count - 1):
        copy_draft(base, title=f"Listing case {number}")
    calls = []
    original = pipeline.sqlite3.connect

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(pipeline.sqlite3, "connect", counted)
    monkeypatch.setattr(draft_listing, "_live", lambda rows, cookies: {})
    assert len(draft_listing.list_drafts(PRINCIPAL, {}, limit=100)["drafts"]) == draft_count
    assert len(calls) == 1


@pytest.mark.parametrize(
    "link_owner,record_hash", [("alice", "hash"), ("alice", None), ("bob", "hash"), (None, None)]
)
def test_listing_approval_matches_owned_product_binding(monkeypatch, link_owner, record_hash):
    _, draft = prepared(monkeypatch)
    if link_owner:
        with store.connect() as conn:
            conn.execute(
                "INSERT INTO draft_products VALUES (?,?,?,?)",
                (draft["draft_id"], link_owner, "case:test:model", record_hash),
            )
    approval = approved(draft)
    expected = publication_store.approval_status(draft, PRINCIPAL)
    monkeypatch.setattr(draft_listing, "_live", lambda rows, cookies: {})
    item = draft_listing.list_drafts(PRINCIPAL, {})["drafts"][0]
    assert item["approval_status"] == expected["status"] == approval["status"] == "approved"
    assert item["product_id"] == ("case:test:model" if link_owner == "alice" else None)
    assert item["record_hash"] == (record_hash if link_owner == "alice" else None)


def test_mcp_and_browser_details_share_the_same_contract(monkeypatch, user_client):
    from app.api import mcp_drafts
    from app.main import app

    _, draft = prepared(monkeypatch)
    mcp = MCPServer("detail-parity")
    tools.register_tools(mcp)
    app.dependency_overrides[mcp_drafts._caller] = lambda: mcp_drafts.Caller(PRINCIPAL, {})
    browser = user_client.get(f"/api/mcp-drafts/{draft['draft_id']}")
    assert browser.status_code == 200
    remote = mcp._tool_manager._tools["get_wiki_draft"].fn(draft["draft_id"])
    assert browser.json() == remote


def test_profile_identity_uses_the_same_verified_user_mapping(monkeypatch):
    from types import SimpleNamespace

    from app.plugin import principal

    info = {"id": 12, "name": "alice", "groups": ["user"]}
    monkeypatch.setattr(tools, "WikiApi", lambda **kw: SimpleNamespace(userinfo=lambda: info))
    monkeypatch.setattr(principal, "WikiApi", lambda **kw: SimpleNamespace(userinfo=lambda _: info))
    assert (
        tools._profile_identity(SimpleNamespace(username="alice", wiki_cookies={}))
        == principal.resolve("alice", {}).profile()
    )
