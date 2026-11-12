"""Shared plugin images test support."""

from __future__ import annotations

import asyncio

from app.images import flow as photo_flow
from app.integrations.mediawiki.fileinfo import normalize_file_name
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server import context as tools
from app.mcp_server.main import mcp
from tests.support.fake_wiki import make_support_plugin_images_fakeapi
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth
from tests.support.tool_dependencies import patch_tool_dependency

MAX = 10 * 1024 * 1024


class _Ctx:
    def __init__(self, result=None, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls = 0

    async def elicit(self, message, schema):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def _allow():
    return None  # Upload write confirmation is handled by the host.


def _candidate_kwargs(url: str = "https://maker.example/p.png") -> dict:
    return {
        "product_id": "case:formd:t1:v2.1",
        "source_page_url": "https://maker.example/t1",
        "image_url": url,
        "match_evidence": "제품 페이지의 V2.1 갤러리 첫 이미지",
        "rights_holder": "FormD",
        "reuse_basis": "제조사 보도자료 이미지 재사용 허용 문구",
    }


_FakeApi = make_support_plugin_images_fakeapi()


def _create_env(monkeypatch, *, created: list | None = None, fail_create: bool = False):
    from app.products import wiki_inputs

    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(wiki_inputs, "is_template_allowed", lambda name: True)
    patch_tool_dependency(
        monkeypatch, "get_template_data", lambda name: {"params": {"사진": {}, "이름": {}}}
    )
    patch_tool_dependency(
        monkeypatch,
        "get_page_snapshot",
        lambda title, **kw: PageSnapshot(title, False, None, None, "", "https://wiki.test/x"),
    )
    monkeypatch.setattr(
        photo_flow,
        "download_chatgpt_image",
        lambda info: {"base64": "eA==", "mime": "image/png", "filename": "a.png"},
    )
    monkeypatch.setattr(photo_flow, "upload_representative_image", lambda *a, **kw: "Rep_abc.png")

    def _create(title, wikitext, **kw):
        if fail_create:
            raise RuntimeError("edit conflict")
        if created is not None:
            created.append(wikitext)
        return PageSnapshot(title, True, 10, "t", wikitext, "https://wiki.test/x")

    patch_tool_dependency(monkeypatch, "create_page", _create)


def _call(name: str, args: dict) -> dict:
    result = asyncio.run(mcp.call_tool(name, args))
    return result.structured_content if hasattr(result, "structured_content") else result


def _verified(monkeypatch, ok: bool = True, *, width=3, height=5):
    def _verify(name):
        if ok:
            return {
                "status": "verified",
                "error_code": None,
                "filename": normalize_file_name(name),
                "mime": "image/png",
                "width": width,
                "height": height,
            }
        return {"status": "failed", "error_code": "verification_failed", "filename": name}

    monkeypatch.setattr(photo_flow, "verify_wiki_file", _verify)
    patch_tool_dependency(monkeypatch, "verify_wiki_file", _verify)


def tools_create(**overrides):
    """도구 함수를 직접 부른다 (MCP 전송 계층 없이 ctx를 넘기기 위해)."""
    fn = tool_definition(mcp, "create_wiki_page").fn
    args = {
        "page_title": "FormD T1 V2.1",
        "template_name": "Case",
        "fields": {"이름": "FormD T1 V2.1"},
        "body_wikitext": "== 개요 ==\n본문",
        **overrides,
    }
    for key in ("representative_image",):
        if isinstance(args.get(key), dict):
            args[key] = tools.ChatGPTFile(**args[key])
    return fn(**args)
