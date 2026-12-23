"""사진 경로 분리, 허가, 검사, 업로드 후 확인."""

from __future__ import annotations

import asyncio

import pytest
from mcp.shared.exceptions import MCPError

import app.images.candidates_store as candidate_store
from app.images import candidates as images
from app.integrations import http
from app.integrations.http import FetchError, FetchResult
from app.integrations.mediawiki import fileinfo
from app.integrations.mediawiki.fileinfo import infobox_references_file, normalize_file_name
from app.wikitext.image_check import inspect_image
from tests.image_samples import gif, jpeg, png
from tests.support.legacy_mcp import mcp
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth
from tests.support.plugin_images import (
    MAX,
    _candidate_kwargs,
    _Ctx,
    _FakeApi,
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


# ─── 외부 이미지 URL ─────────────────────────────────────────────────────────


def test_external_image_is_a_separate_pending_candidate(monkeypatch):
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    row = images.register_external_candidate("alice", **_candidate_kwargs())
    assert row["status"] == "validated"
    assert row["rights_status"] == "attributed"
    assert "file_id" not in row
    assert candidate_store.get_image_candidate(row["candidate_id"], "bob") is None


def test_external_candidate_requires_image_url_and_defaults_provenance(monkeypatch):
    kwargs = _candidate_kwargs()
    kwargs["image_url"] = " "
    with pytest.raises(ValueError, match="image_url"):
        images.register_external_candidate("alice", **kwargs)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    minimal = images.register_external_candidate("alice", image_url="https://maker.example/p.png")
    assert minimal["status"] == "validated"
    assert minimal["rights_status"] == "attributed"
    assert minimal["rights_holder"] == "maker.example"
    assert minimal["source_page_url"] == "https://maker.example/p.png"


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


def test_external_upload_blocks_rejected_rights_without_elicitation(monkeypatch):
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(images, "fetch", lambda url, **kw: FetchResult(url, 200, {}, png(640, 480)))
    row = images.register_external_candidate("alice", **_candidate_kwargs())
    candidate_store.update_image_candidate(row["candidate_id"], rights_status="rejected")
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


@pytest.mark.parametrize(
    "declared,mime_ok",
    [
        ("image/jpg", True),
        ("image/pjpeg; charset=binary", True),
        ("IMAGE/JPG", True),
        ("image/jpeg", True),
        ("image/png", False),
        ("image/x-jpg", False),
    ],
)
def test_declared_jpeg_aliases_are_accepted_for_jpeg_bytes(monkeypatch, declared, mime_ok):
    from app.images import candidates

    content = jpeg(1200, 900)
    monkeypatch.setattr(
        candidates,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": declared}, content),
    )
    body, check = candidates.fetch_external_image("https://cdn.example/a.jpg")
    assert (body == content) is mime_ok
    if mime_ok:
        assert check["mime"] == "image/jpeg"
    else:
        assert check["file_validation"]["result"] == "invalid_format"


def test_a_jpeg_alias_does_not_excuse_other_bytes(monkeypatch):
    from app.images import candidates

    monkeypatch.setattr(
        candidates,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "image/jpg"}, png(900, 700)),
    )
    body, check = candidates.fetch_external_image("https://cdn.example/a")
    assert body is None and check["error_code"] == "invalid_image"


def test_exif_axes_are_swapped_only_for_quarter_turn_jpegs():
    from io import BytesIO

    from PIL import Image

    from app.wikitext.image_check import exif_swaps_axes

    def encoded(orientation, image_format="JPEG"):
        exif, out = Image.Exif(), BytesIO()
        exif[0x0112] = orientation
        Image.new("RGB", (40, 30)).save(out, format=image_format, exif=exif)
        return out.getvalue()

    assert [n for n in range(1, 9) if exif_swaps_axes(encoded(n))] == [5, 6, 7, 8]
    # The check reports stored pixels, so size limits do not depend on metadata.
    check = inspect_image(encoded(6), max_bytes=MAX)
    assert (check.width, check.height) == (40, 30)
    assert not exif_swaps_axes(encoded(6, "PNG"))
    assert not exif_swaps_axes(jpeg()) and not exif_swaps_axes(encoded(6)[:40])
    assert not exif_swaps_axes(b"")
