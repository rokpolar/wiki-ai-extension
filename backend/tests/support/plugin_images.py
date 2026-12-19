"""Shared plugin images test support."""

from __future__ import annotations

import asyncio

from app.images import flow as photo_flow
from app.integrations.mediawiki.fileinfo import normalize_file_name
from tests.support.fake_wiki import make_support_plugin_images_fakeapi
from tests.support.legacy_mcp import mcp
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
