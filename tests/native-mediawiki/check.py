"""Exercise the candidate against a private backup copy and an isolated real MediaWiki."""

import asyncio
import base64
import hashlib
import json
import os
import re
from html import unescape
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import app.storage.db as db
import app.storage.draft_rows as draft_rows
import requests
from app.core.config import settings
from app.documents import pipeline
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.identity import resolve
from app.integrations.mediawiki.revisions import get_page_snapshot
from app.services.auth import wiki_clientlogin

expected_commit = os.environ["EXPECTED_BUILD_COMMIT"]
expected_hash = os.environ["EXPECTED_TOOL_CONTRACT_HASH"]
expected_tools = int(os.environ["EXPECTED_TOOL_COUNT"])
expected_tables = int(os.environ["EXPECTED_TABLE_COUNT"])
assert os.environ["PLUGIN_BUILD_COMMIT"] == expected_commit
assert len(expected_commit) == 40 and len(expected_hash) == 64
assert Path("/data/plugin/.validation-snapshot").is_file()
assert settings.MW_SITE_URL == "http://wiki/"
assert settings.REDIS_URL == "redis://redis:6379/0"
assert settings.PLUGIN_DB_PATH == "/data/plugin/plugin.sqlite3"
fixture = json.loads(Path("/run/native-fixture.json").read_text())
login = wiki_clientlogin(fixture["username"], fixture["password"])
cookies = login.cookies
who = resolve(login.username, cookies)
general = WikiApi(cookies=cookies).get(
    action="query", meta="siteinfo", siprop="general"
)
assert general["query"]["general"]["wikiid"] == "nativecheck"

with db.connect() as conn:
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
assert len(tables) == expected_tables

text = "== 안내 ==\n이 문서는 격리 환경의 검증을 위해 작성한 합성 문서다."
sources = [
    {
        "source_id": "fixture-user",
        "kind": "user_provided",
        "evidence": text,
        "targets": ["document"],
    }
]
run = "native-" + os.environ["PLUGIN_BUILD_COMMIT"][:12]


def prepare_and_submit(title, intent):
    preparation = pipeline.prepare(who, cookies, title, run + intent, intent)
    assert preparation["prepared"], preparation
    checked = pipeline.validate(
        who,
        cookies,
        "",
        text,
        preparation_id=preparation["preparation_id"],
        sources=sources,
    )
    assert checked["ready"], checked
    result = asyncio.run(
        pipeline.submit(
            who,
            cookies,
            preparation["preparation_id"],
            intent,
            "smoke-submit",
            text,
            checked["candidate_hash"],
            sources=sources,
        )
    )
    return preparation, result


published_title = "Native validation document " + fixture["suffix"]
preparation, published = prepare_and_submit(published_title, "publish")
assert published["published"] and published["namespace"] == 0
assert published["revision_id"] > 0
receipt = pipeline.read_submission(who, preparation["preparation_id"], "smoke-submit")
assert receipt["published"] and receipt["revision_id"] == published["revision_id"]
assert get_page_snapshot(published_title, wiki_cookies=cookies).wikitext == text

draft_title = "Native validation draft " + fixture["suffix"]
_, saved = prepare_and_submit(draft_title, "draft")
assert saved["outcome"] == "draft_saved" and saved["saved"] and not saved["published"]
assert saved["storage_backend"] == "sqlite" and saved["visibility"] == "private"
assert saved["management_url"].startswith(settings.web_public_url + "/mcp-drafts?")
draft = draft_rows.get_draft(saved["draft_id"], who.username)
assert not get_page_snapshot(draft_title, wiki_cookies=cookies).exists

browser = requests.Session()
base = "http://127.0.0.1:8000"
csrf_response = browser.get(base + "/api/auth/csrf", timeout=20)
csrf_response.raise_for_status()
cookie = SimpleCookie(csrf_response.headers["set-cookie"])["ai_extension_login"]
assert cookie["path"] == "/" and cookie["httponly"]
response = browser.post(
    base + "/api/auth/login",
    data={
        "username": fixture["username"],
        "password": fixture["password"],
    },
    headers={
        "Origin": settings.web_public_url,
        "Sec-Fetch-Site": "same-origin",
        "X-CSRF-Token": csrf_response.json()["csrf_token"],
    },
    timeout=30,
)
assert response.status_code == 200, response.status_code
assert (
    SimpleCookie(response.headers["set-cookie"])["ai_extension_session"]["path"] == "/"
)
token_response = browser.get(base + "/api/mcp-drafts/csrf", timeout=30)
token_response.raise_for_status()
headers = {
    "Origin": settings.web_public_url,
    "Sec-Fetch-Site": "same-origin",
    "X-CSRF-Token": token_response.json()["csrf_token"],
}
response = browser.get(base + f"/api/mcp-drafts/{draft['draft_id']}/render", timeout=30)
assert response.status_code == 200 and response.json()["document"]
edited = text + "\n검토 화면에서 합성 문장을 추가했다."
response = browser.post(
    base + f"/api/mcp-drafts/{draft['draft_id']}/edit",
    json={
        "expected_content_hash": draft["content_hash"],
        "wikitext": edited,
        "idempotency_key": "browser-edit",
    },
    headers=headers,
    timeout=30,
)
assert response.status_code == 200, response.text
child = draft_rows.get_draft(response.json()["draft_id"], who.username)
assert child["wikitext"] == edited and child["draft_id"] != draft["draft_id"]
assert draft_rows.get_draft(draft["draft_id"], who.username)["wikitext"] == text
response = browser.post(
    base + f"/api/mcp-drafts/{child['draft_id']}/approval",
    json={
        "content_hash": child["content_hash"],
        "decision": "approve",
    },
    headers=headers,
    timeout=30,
)
assert (
    response.status_code == 200 and response.json()["approval_status"] == "approved"
), response.text
response = browser.post(
    base + f"/api/mcp-drafts/{child['draft_id']}/publish",
    json={
        "content_hash": child["content_hash"],
        "edit_summary": "Isolated refactor validation",
    },
    headers=headers,
    timeout=60,
)
assert response.status_code == 200 and response.json()["published"], response.text
browser_publication = response.json()
assert browser_publication["revision_id"] > 0
assert get_page_snapshot(draft_title, wiki_cookies=cookies).wikitext == edited
response = browser.get(base + f"/api/mcp-drafts/{child['draft_id']}", timeout=30)
assert response.status_code == 200
assert response.json()["management_url"].startswith(
    settings.web_public_url + "/mcp-drafts?"
)
for path in ("/", "/login", "/mcp-drafts"):
    response = browser.get(base + path, timeout=20)
    assert (
        response.status_code == 200 and 'window.AI_EXTENSION_BASE = ""' in response.text
    )
    assert "{{WIKI_PUBLIC_URL}}" not in response.text
with db.connect() as conn:
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

# Use a real OAuth + MCP transport session in the isolated wiki realm.
oauth = requests.Session()
mcp_base = "http://127.0.0.1:8001"
callback = "https://client.validation.test/callback"
response = oauth.post(
    mcp_base + "/register",
    json={
        "client_name": "Codex isolated native check",
        "redirect_uris": [callback],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "scope": "wiki:read",
    },
    timeout=30,
)
response.raise_for_status()
client_id = response.json()["client_id"]
verifier = "native-code-verifier-" + "a" * 48
challenge = (
    base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    .decode()
    .rstrip("=")
)
response = oauth.get(
    mcp_base + "/authorize",
    params={
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": callback,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "nativecheck",
        "scope": "wiki:read",
        "resource": settings.plugin_resource_url,
    },
    allow_redirects=False,
    timeout=30,
)
assert response.status_code == 302
transaction = parse_qs(urlsplit(response.headers["location"]).query)["transaction"][0]
response = oauth.get(
    mcp_base + "/oauth/wiki-login", params={"transaction": transaction}, timeout=30
)
response.raise_for_status()
form = {
    name: unescape(value)
    for name, value in re.findall(
        r'name="(transaction|csrf_token)" value="([^"]*)"', response.text
    )
}
response = oauth.post(
    mcp_base + "/oauth/wiki-login",
    data={
        **form,
        "username": fixture["username"],
        "password": fixture["password"],
        "action": "approve",
    },
    headers={"Origin": settings.plugin_public_url, "Sec-Fetch-Site": "same-origin"},
    allow_redirects=False,
    timeout=30,
)
assert response.status_code == 302, response.status_code
code = parse_qs(urlsplit(response.headers["location"]).query)["code"][0]
response = oauth.post(
    mcp_base + "/token",
    data={
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "code_verifier": verifier,
        "redirect_uri": callback,
        "resource": settings.plugin_resource_url,
    },
    timeout=30,
)
response.raise_for_status()
rpc_headers = {
    "Authorization": "Bearer " + response.json()["access_token"],
    "Accept": "application/json, text/event-stream",
}


def rpc(method, identifier, params):
    with requests.post(
        mcp_base + "/mcp",
        headers=rpc_headers,
        json={
            "jsonrpc": "2.0",
            "id": identifier,
            "method": method,
            "params": params,
        },
        stream=True,
        timeout=30,
    ) as response:
        response.raise_for_status()
        if response.headers.get("mcp-session-id"):
            rpc_headers["Mcp-Session-Id"] = response.headers["mcp-session-id"]
        if "application/json" in response.headers.get("content-type", ""):
            payload = response.json()
        else:
            data = []
            for line in response.iter_lines():
                if line.startswith(b"data:"):
                    data.append(line[5:].lstrip())
                elif not line and data:
                    payload = json.loads(b"\n".join(data))
                    break
            else:
                raise AssertionError(
                    "MCP response contained no complete SSE data event"
                )
        assert "error" not in payload, payload
        return payload["result"]


initialized = rpc(
    "initialize",
    1,
    {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "codex-nativecheck", "version": "1.0.0"},
    },
)
rpc_headers["MCP-Protocol-Version"] = initialized["protocolVersion"]
with requests.post(
    mcp_base + "/mcp",
    headers=rpc_headers,
    json={
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
    },
    timeout=30,
) as response:
    response.raise_for_status()
listed = rpc("tools/list", 2, {})
assert len(listed["tools"]) == expected_tools
called = rpc(
    "tools/call", 3, {"name": "get_profile", "arguments": {"execution_path": "web"}}
)
profile = called.get("structuredContent")
if not profile:
    profile = json.loads(
        next(item["text"] for item in called["content"] if item.get("type") == "text")
    )
assert profile["build_commit"] == os.environ["PLUGIN_BUILD_COMMIT"]
assert profile["username"] == fixture["username"]
assert profile["tool_contract_hash"] == expected_hash
print(
    json.dumps(
        {
            "isolated_wiki": "nativecheck",
            "tables": len(tables),
            "document_revision": published["revision_id"],
            "browser_draft_revision": browser_publication["revision_id"],
            "draft_edit_versions_preserved": True,
            "root_cookies": True,
            "workspace_origin_csrf": True,
            "integrity": "ok",
            "build_commit": os.environ["PLUGIN_BUILD_COMMIT"],
            "oauth_mcp_get_profile": True,
            "tools": expected_tools,
            "tool_contract_hash": profile["tool_contract_hash"],
        }
    )
)
