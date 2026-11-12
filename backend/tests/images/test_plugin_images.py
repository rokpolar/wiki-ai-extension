"""사진 경로 분리, 허가, 검사, 업로드 후 확인."""

from __future__ import annotations

import asyncio

import pytest
from mcp.shared.exceptions import MCPError

import app.images.candidates_store as candidate_store
from app.images import candidates as images
from app.images import flow as photo_flow
from app.integrations import http
from app.integrations.http import FetchError, FetchResult
from app.integrations.mediawiki import fileinfo
from app.integrations.mediawiki.fileinfo import infobox_references_file, normalize_file_name
from app.mcp_server.main import mcp
from app.wikitext.image_check import inspect_image
from tests.image_samples import gif, jpeg, png
from tests.storage_fixtures import orphan_rows
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth
from tests.support.plugin_images import (
    MAX,
    _allow,
    _candidate_kwargs,
    _create_env,
    _Ctx,
    _FakeApi,
    _verified,
    tools_create,
)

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


def test_attachment_write_does_not_require_elicitation():
    ctx = _Ctx(error=MCPError(-32603, "no back channel"))
    result = asyncio.run(photo_flow.ask_photo_approval(ctx, owner="alice", count=1, placement="x"))
    assert result["decision"] == "allow"
    assert ctx.calls == 0


# ─── 외부 이미지 URL ─────────────────────────────────────────────────────────


def test_external_image_is_a_separate_pending_candidate(monkeypatch):
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    row = images.register_external_candidate("alice", **_candidate_kwargs())
    assert row["status"] == "rights_review_required"
    assert row["rights_status"] == "needs_review"
    assert "file_id" not in row
    assert candidate_store.get_image_candidate(row["candidate_id"], "bob") is None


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


def test_external_upload_requires_rights_independently_of_host_confirmation(monkeypatch):
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    row = images.register_external_candidate("alice", **_candidate_kwargs())
    ctx = _Ctx(error=MCPError(-32603, "no back channel"))
    fn = tool_definition(mcp, "upload_image_candidate").fn
    result = asyncio.run(fn(candidate_id=row["candidate_id"], page_title="T1", ctx=ctx))
    assert result["error_code"] == "rights_review_required"
    assert ctx.calls == 0


# ─── 위키 파일 ─────────────────────────────────────────────────────────────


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
    assert orphan_rows("alice")[0]["filenames"] == ["Rep_abc.png"]


def test_required_policy_without_any_photo_does_not_create(monkeypatch):
    created: list = []
    _create_env(monkeypatch, created=created)
    out = asyncio.run(tools_create(image_policy="required"))
    assert out["saved"] is False
    assert created == []


def test_unavailable_dialog_does_not_block_attachment_upload(monkeypatch):
    created: list = []
    _create_env(monkeypatch, created=created)
    _verified(monkeypatch)
    out = asyncio.run(
        tools_create(
            representative_image={"download_url": "https://f/x", "file_id": "1"},
            ctx=_Ctx(error=MCPError(-32603, "x")),
        )
    )
    assert out["saved"] is True
    assert out["photo_decision"] == "allow"
    assert "|사진=Rep_abc.png" in created[0]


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
    orphan = orphan_rows("alice")
    assert orphan[0]["filenames"] == ["Rep_abc.png"]
    assert "edit conflict" in orphan[0]["reason"]


def test_infobox_url_is_rejected_before_any_upload(monkeypatch):
    _create_env(monkeypatch)
    with pytest.raises(ValueError, match="위키 파일명"):
        asyncio.run(tools_create(fields={"사진": "https://maker.example/p.png"}))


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
