"""사진 경로 분리, 허가, 검사, 업로드 후 확인."""

from __future__ import annotations

import asyncio

import pytest
from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation
from mcp.shared.exceptions import MCPError

from app.content.image_check import inspect_image
from app.integrations import http
from app.integrations.http import FetchError, FetchResult
from app.integrations.mediawiki import fileinfo
from app.integrations.mediawiki.fileinfo import infobox_references_file, normalize_file_name
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import images, photo_flow, store, tools
from app.plugin.main import mcp
from tests.image_samples import gif, jpeg, png
from tests.test_plugin import _stub_tool_auth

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
    return AcceptedElicitation(data=photo_flow.PhotoConsent(decision="allow"))


# ─── 이미지 바이트 검사 ──────────────────────────────────────────────────────


def test_valid_samples_pass_with_dimensions():
    assert inspect_image(png(3, 5), max_bytes=MAX).as_dict()["width"] == 3
    assert inspect_image(jpeg(4, 3), max_bytes=MAX).height == 3
    assert inspect_image(gif(), max_bytes=MAX).mime == "image/gif"


@pytest.mark.parametrize(
    ("content", "filename", "code"),
    [
        (b"<!doctype html><html></html>", "photo.jpg", "invalid_image"),
        (png(), "photo.jpg", "invalid_image"),
        (png()[:-12], "photo.png", "invalid_image"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, None, "invalid_image"),
    ],
    ids=["html", "disguised-extension", "truncated", "broken-header"],
)
def test_bad_images_are_rejected(content, filename, code):
    check = inspect_image(content, filename=filename, max_bytes=MAX)
    assert not check.ok
    assert check.error_code == code


def test_oversized_bytes_and_pixels_are_rejected():
    assert inspect_image(png(), max_bytes=10).error_code == "file_too_large"
    assert inspect_image(png(100, 100), max_bytes=MAX, max_pixels=50).error_code == "file_too_large"


# ─── 허가 ───────────────────────────────────────────────────────────────────


def test_dialog_failure_is_not_a_decline_and_not_an_allow():
    unavailable = asyncio.run(
        photo_flow.ask_photo_approval(
            _Ctx(error=MCPError(-32603, "no back channel")), owner="alice", count=1, placement="x"
        )
    )
    declined = asyncio.run(
        photo_flow.ask_photo_approval(
            _Ctx(DeclinedElicitation()), owner="alice", count=1, placement="x"
        )
    )
    allowed = asyncio.run(
        photo_flow.ask_photo_approval(_Ctx(_allow()), owner="alice", count=1, placement="x")
    )
    assert unavailable["decision"] == "approval_unavailable"
    assert unavailable["correlation_id"]
    assert declined["decision"] == "user_declined"
    assert allowed["decision"] == "allow"


def test_preapproval_requires_the_dialog_and_respects_limits():
    assert asyncio.run(photo_flow.ask_preapproval(None, "x")) is False
    store.create_preapproval(
        "alice", scope={"sources": ["attachment"], "namespaces": [0]}, max_files=2, ttl_sec=3600
    )
    first = asyncio.run(photo_flow.ask_photo_approval(None, owner="alice", count=2, placement="x"))
    second = asyncio.run(photo_flow.ask_photo_approval(None, owner="alice", count=1, placement="x"))
    other = asyncio.run(photo_flow.ask_photo_approval(None, owner="bob", count=1, placement="x"))
    assert first["decision"] == "preapproved"
    assert second["decision"] == "approval_unavailable"
    assert other["decision"] == "approval_unavailable"


def test_revoked_preapproval_is_not_used():
    row = store.create_preapproval(
        "alice", scope={"sources": ["attachment"], "namespaces": [0]}, max_files=5, ttl_sec=3600
    )
    assert store.revoke_preapproval(row["approval_id"], "bob") is False
    assert store.revoke_preapproval(row["approval_id"], "alice") is True
    result = asyncio.run(photo_flow.ask_photo_approval(None, owner="alice", count=1, placement="x"))
    assert result["decision"] == "approval_unavailable"


# ─── 외부 이미지 URL ─────────────────────────────────────────────────────────


def _candidate_kwargs(url: str = "https://maker.example/p.png") -> dict:
    return {
        "product_id": "case:formd:t1:v2.1",
        "source_page_url": "https://maker.example/t1",
        "image_url": url,
        "match_evidence": "제품 페이지의 V2.1 갤러리 첫 이미지",
        "rights_holder": "FormD",
        "reuse_basis": "제조사 보도자료 이미지 재사용 허용 문구",
    }


def test_external_image_is_a_separate_pending_candidate(monkeypatch):
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png()))
    row = images.register_external_candidate("alice", **_candidate_kwargs())
    assert row["status"] == "validated"
    assert row["review_status"] == "pending_review"
    assert "file_id" not in row
    assert store.get_image_candidate(row["candidate_id"], "bob") is None


def test_external_candidate_requires_provenance():
    kwargs = _candidate_kwargs()
    kwargs["reuse_basis"] = " "
    with pytest.raises(ValueError, match="reuse_basis"):
        images.register_external_candidate("alice", **kwargs)


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (FetchError("FETCH_TIMEOUT", "slow"), "download_timeout"),
        (FetchError("RESPONSE_TOO_LARGE", "big"), "file_too_large"),
        (FetchError("URL_NOT_ALLOWED", "private"), "source_blocked"),
    ],
)
def test_external_download_failures_are_classified(monkeypatch, error, code):
    def _raise(url, **kw):
        raise error

    monkeypatch.setattr(images, "fetch", _raise)
    content, check = images.fetch_external_image("https://maker.example/p.png")
    assert content is None
    assert check["error_code"] == code


def test_external_download_refuses_private_hosts(monkeypatch):
    monkeypatch.setattr(http, "resolve_host", lambda host: ["10.0.0.5"])
    content, check = images.fetch_external_image("https://intranet.example/p.png")
    assert content is None
    assert check["error_code"] == "source_blocked"


def test_external_download_sends_no_cookies(monkeypatch):
    seen = {}

    def _fetch(url, *, session, **kw):
        seen["cookies"] = dict(session.cookies)
        return FetchResult(url, 403, {}, b"")

    monkeypatch.setattr(images, "fetch", _fetch)
    _, check = images.fetch_external_image("https://maker.example/p.png")
    assert seen["cookies"] == {}
    assert check["error_code"] == "source_blocked"


def test_external_upload_needs_rights_review_in_the_dialog(monkeypatch):
    candidate = {**_candidate_kwargs()}
    declined_rights = AcceptedElicitation(
        data=photo_flow.ExternalImageConsent(decision="allow", rights_reviewed=False)
    )
    result = asyncio.run(photo_flow.ask_external_upload(_Ctx(declined_rights), candidate))
    assert result["decision"] == "user_declined"
    store.create_preapproval(
        "alice", scope={"sources": ["attachment"], "namespaces": [0]}, max_files=5, ttl_sec=3600
    )
    assert asyncio.run(photo_flow.ask_external_upload(None, candidate))["decision"] == (
        "approval_unavailable"
    )


# ─── 위키 파일 ─────────────────────────────────────────────────────────────


class _FakeApi:
    def __init__(self, payload):
        self.payload = payload

    def __call__(self, **kw):
        return self

    def get(self, **params):
        return self.payload


def test_existing_wiki_file_is_verified_by_imageinfo(monkeypatch):
    payload = {
        "query": {
            "pages": [
                {
                    "title": "파일:T1 V2.1.png",
                    "imageinfo": [
                        {
                            "size": 1200,
                            "width": 800,
                            "height": 600,
                            "mime": "image/png",
                            "url": "https://wiki.test/images/a.png",
                            "thumburl": "https://wiki.test/images/thumb/a.png",
                        }
                    ],
                }
            ]
        }
    }
    monkeypatch.setattr(fileinfo, "WikiApi", _FakeApi(payload))
    checked = fileinfo.verify_wiki_file("파일:T1_V2.1.png")
    assert checked["status"] == "verified"
    assert checked["filename"] == "T1 V2.1.png"
    assert normalize_file_name("파일:T1_V2.1.png") == "T1_V2.1.png"
    assert checked["thumb_url"]


def test_description_page_without_file_is_not_verified(monkeypatch):
    payload = {"query": {"pages": [{"title": "파일:x.png", "imageinfo": []}]}}
    monkeypatch.setattr(fileinfo, "WikiApi", _FakeApi(payload))
    assert fileinfo.verify_wiki_file("x.png")["error_code"] == "verification_failed"


@pytest.mark.parametrize(
    "value",
    ["https://maker.example/p.png", "[[파일:p.png|thumb]]", "p.png|200px", "{{틀}}"],
)
def test_infobox_file_names_reject_urls_and_markup(value):
    assert normalize_file_name(value) is None


def test_infobox_reference_is_checked_in_the_final_wikitext():
    text = "{{Case\n|이름=T1\n|사진=T1_v2.png\n}}\n본문"
    assert infobox_references_file(text, "Case", "사진", "파일:T1 v2.png")
    assert not infobox_references_file(text, "Case", "사진", "other.png")


# ─── 문서 생성과 사진 ────────────────────────────────────────────────────────


def _create_env(monkeypatch, *, created: list | None = None, fail_create: bool = False):
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(tools, "is_template_allowed", lambda name: True)
    monkeypatch.setattr(
        tools, "get_template_data", lambda name: {"params": {"사진": {}, "이름": {}}}
    )
    monkeypatch.setattr(
        tools,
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

    monkeypatch.setattr(tools, "create_page", _create)


def _call(name: str, args: dict) -> dict:
    result = asyncio.run(mcp.call_tool(name, args))
    return result.structured_content if hasattr(result, "structured_content") else result


def _verified(monkeypatch, ok: bool = True):
    def _verify(name):
        if ok:
            return {
                "status": "verified",
                "error_code": None,
                "filename": normalize_file_name(name),
                "mime": "image/png",
            }
        return {"status": "failed", "error_code": "verification_failed", "filename": name}

    monkeypatch.setattr(photo_flow, "verify_wiki_file", _verify)
    monkeypatch.setattr(tools, "verify_wiki_file", _verify)


def test_required_photo_failure_does_not_create_the_page(monkeypatch):
    created: list = []
    _create_env(monkeypatch, created=created)
    _verified(monkeypatch, ok=False)
    out = asyncio.run(
        tools_create(
            image_policy="required",
            representative_image={"download_url": "https://f/x", "file_id": "1"},
            ctx=_Ctx(_allow()),
        )
    )
    assert out["saved"] is False
    assert created == []
    assert store.list_orphan_uploads("alice")[0]["filenames"] == ["Rep_abc.png"]


def test_required_policy_without_any_photo_does_not_create(monkeypatch):
    created: list = []
    _create_env(monkeypatch, created=created)
    out = asyncio.run(tools_create(image_policy="required"))
    assert out["saved"] is False
    assert created == []


def test_unavailable_dialog_does_not_publish_text_only(monkeypatch):
    created: list = []
    _create_env(monkeypatch, created=created)
    out = asyncio.run(
        tools_create(
            representative_image={"download_url": "https://f/x", "file_id": "1"},
            ctx=_Ctx(error=MCPError(-32603, "x")),
        )
    )
    assert out["saved"] is False
    assert out["photo_decision"] == "approval_unavailable"
    assert created == []


def test_verified_photo_is_written_and_referenced(monkeypatch):
    created: list = []
    _create_env(monkeypatch, created=created)
    _verified(monkeypatch)
    out = asyncio.run(
        tools_create(
            image_policy="required",
            representative_image={"download_url": "https://f/x", "file_id": "1"},
            ctx=_Ctx(_allow()),
        )
    )
    assert out["saved"] is True
    assert "|사진=Rep_abc.png" in created[0]
    assert out["infobox_image_referenced"] is True


def test_existing_wiki_file_satisfies_required_policy(monkeypatch):
    created: list = []
    _create_env(monkeypatch, created=created)
    _verified(monkeypatch)
    out = asyncio.run(tools_create(image_policy="required", existing_image_filename="파일:Old.png"))
    assert out["saved"] is True
    assert "|사진=Old.png" in created[0]


def test_upload_then_page_failure_is_recorded_not_deleted(monkeypatch):
    _create_env(monkeypatch, fail_create=True)
    _verified(monkeypatch)
    with pytest.raises(RuntimeError):
        asyncio.run(
            tools_create(
                representative_image={"download_url": "https://f/x", "file_id": "1"},
                ctx=_Ctx(_allow()),
            )
        )
    orphan = store.list_orphan_uploads("alice")
    assert orphan[0]["filenames"] == ["Rep_abc.png"]
    assert "edit conflict" in orphan[0]["reason"]


def test_infobox_url_is_rejected_before_any_upload(monkeypatch):
    _create_env(monkeypatch)
    with pytest.raises(ValueError, match="위키 파일명"):
        asyncio.run(tools_create(fields={"사진": "https://maker.example/p.png"}))


def tools_create(**overrides):
    """도구 함수를 직접 부른다 (MCP 전송 계층 없이 ctx를 넘기기 위해)."""
    fn = mcp._tool_manager._tools["create_wiki_page"].fn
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


def test_gallery_reports_each_warning_without_overwriting(monkeypatch):
    import base64
    from unittest.mock import MagicMock

    from app.integrations.mediawiki import uploads

    fake = MagicMock()
    fake.upload.side_effect = [
        {"result": "Warning", "warnings": {"was-deleted": "a.png"}},
        {"result": "Warning", "warnings": {"duplicate": ["Existing.png"]}},
        {"result": "Warning", "warnings": {"exists": "c.png"}},
        {"result": "Success", "filename": "c_retry.png"},
    ]
    monkeypatch.setattr(uploads, "user_site", lambda cookies: fake)
    payloads = [
        {"mime": "image/png", "base64": base64.b64encode(bytes([i])).decode()} for i in range(3)
    ]
    reports = uploads.upload_gallery_reports(
        payloads, page_title="T1", task_id="t", wiki_cookies={"s": "1"}, wiki_username="alice"
    )
    assert [item["status"] for item in reports] == ["failed", "uploaded", "uploaded"]
    assert reports[0]["error_code"] == "upload_warning"
    assert reports[1]["filename"] == "Existing.png"
    assert reports[2]["filename"] == "c_retry.png"
    assert all(call.kwargs["ignore"] is False for call in fake.upload.call_args_list)
