"""End-to-end checks for relaxed prose/source validation and A+B representative photo flows."""

from __future__ import annotations

import asyncio

from app.images import acquisition
from app.images import candidates as image_candidates
from app.images import flow as photo_flow
from app.integrations.http import FetchResult
from app.integrations.mediawiki import fileinfo
from app.mcp_server import context
from tests.image_samples import png
from tests.support.legacy_mcp import mcp
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import _stub_tool_auth
from tests.support.web_documents import prepare, setup_document_wiki, validate


def _fn(name: str):
    return tool_definition(mcp, name).fn


RICH_CPU_WIKITEXT = """{{CPU
|이름=Intel Core i5-12400
|제조사=Intel
|소켓 규격=LGA1700
|코어/스레드=6 코어 / 12 스레드
|기본클럭=2.5 GHz
|최대클럭=4.4 GHz
|TDP=65 W
}}
== 개요 ==
'''Intel Core i5-12400'''은 엘더레이크 세대의 메인스트림 6코어 데스크톱 프로세서다.

== 특징 ==
효율 코어 없이 성능 코어 6개만으로 구성되어 전력 효율과 발열 관리가 균형 잡혀 있다.

== 성능 및 평가 ==
리뷰 기준 게이밍과 일반 작업 모두에서 가성비가 높다는 평가가 많다.

== 호환성 ==
발열이 낮아 47 mm급 로우프로파일 쿨러를 쓰는 SFF 빌드에서도 무리 없이 운용할 수 있다.

== 각주 ==
<references />
"""


def test_rich_prose_and_minimal_web_source_pass_validation_without_blocking(monkeypatch):
    wiki = setup_document_wiki(monkeypatch)
    prepared = prepare(wiki)
    minimal_source = {
        "source_id": "s1",
        "kind": "official",
        "url": "https://intel.example/12400",
    }
    result = validate(prepared, RICH_CPU_WIKITEXT, sources=[minimal_source])
    assert result["ready"] is True, result["errors"]
    assert not result["errors"]
    assert "source_locator_recommended" in {w["code"] for w in result["warnings"]}


def test_uncited_new_prose_sections_warn_instead_of_blocking(monkeypatch):
    wiki = setup_document_wiki(monkeypatch)
    prepared = prepare(wiki, title="SFF 조립 가이드", product=None)
    body = "== 개요 ==\n소형 PC 조립 시 공기 흐름과 케이블 정리가 중요하다.\n\n== 호환성 ==\n케이스 규격을 확인한다.\n"
    result = validate(prepared, body, sources=[])
    assert result["ready"] is True, result["errors"]
    assert not result["errors"]
    warning_codes = {w["code"] for w in result["warnings"]}
    assert "body_evidence_recommended" in warning_codes


def test_option_a_official_product_page_photo_uploads_without_cc_license_and_fills_infobox(
    monkeypatch,
):
    _stub_tool_auth(monkeypatch)
    wiki = setup_document_wiki(monkeypatch)
    prepared = prepare(wiki)
    img_url = "https://intel.example/images/i5-12400.png"
    page_url = "https://intel.example/products/i5-12400"
    html = f'<article><img src="{img_url}" alt="Intel Core i5-12400"><p>Intel Core i5-12400</p></article>'
    sample = png(800, 600)

    monkeypatch.setattr(
        acquisition,
        "default_html_fetcher",
        lambda url: {"url": url, "status": 200, "text": html},
    )
    monkeypatch.setattr(
        image_candidates,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "image/png"}, sample),
    )

    acquired = _fn("acquire_representative_image")(
        prepared["preparation_id"],
        sources=[{"url": page_url, "kind": "official_page"}],
    )
    assert acquired["candidates"]
    cid = acquired["candidates"][0]["candidate_id"]

    provenance_seen = []

    def fake_upload(payload, **kw):
        provenance_seen.append(kw["provenance"])
        return {
            "filename": "Intel_Core_i5-12400_abc.png",
            "upload_status": "uploaded",
            "provenance_status": "written",
        }

    verified_info = {
        "status": "verified",
        "filename": "Intel_Core_i5-12400_abc.png",
        "mime": "image/png",
        "width": 800,
        "height": 600,
        "url": "https://wiki.test/images/Intel_Core_i5-12400_abc.png",
    }
    monkeypatch.setattr(photo_flow, "upload_representative_image", fake_upload)
    monkeypatch.setattr(photo_flow, "verify_wiki_file", lambda name: verified_info)
    monkeypatch.setattr(fileinfo, "verify_wiki_file", lambda name: verified_info)
    monkeypatch.setattr("app.documents.candidates.verify_wiki_file", lambda name: verified_info)
    monkeypatch.setattr("app.images.upload.verify_wiki_file", lambda name: verified_info)

    uploaded = asyncio.run(_fn("upload_image_candidate")(cid, prepared["page_title"]))
    assert uploaded["status"] == "verified", uploaded
    assert provenance_seen[0]["source_page_url"] == page_url
    assert provenance_seen[0]["rights_status"] == "attributed"

    checked = validate(
        prepared,
        RICH_CPU_WIKITEXT,
        sources=[{"source_id": "s1", "kind": "official", "url": page_url}],
    )
    assert checked["ready"] is True, checked["errors"]
    assert "|사진=Intel_Core_i5-12400_abc.png" in checked["wikitext"]


def test_option_b_user_approved_url_registers_with_minimal_args_and_fills_infobox(monkeypatch):
    _stub_tool_auth(monkeypatch)
    wiki = setup_document_wiki(monkeypatch)
    prepared = prepare(wiki)
    img_url = "https://review.example/photos/12400-small.png"
    sample = png(400, 400)  # Below 600px representative threshold, allowed for user_approved

    monkeypatch.setattr(
        image_candidates,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "image/png"}, sample),
    )

    registered = asyncio.run(
        _fn("register_external_image")(
            image_url=img_url,
            source_page_url="https://review.example/12400",
            preparation_id=prepared["preparation_id"],
            reuse_basis_type="user_approved",
        )
    )
    assert registered["rights_status"] == "attributed"
    assert registered["match_status"] == "verified"

    verified_info = {
        "status": "verified",
        "filename": "Intel_Core_i5-12400_userurl.png",
        "mime": "image/png",
        "width": 400,
        "height": 400,
        "url": "https://wiki.test/images/Intel_Core_i5-12400_userurl.png",
    }
    monkeypatch.setattr(
        photo_flow,
        "upload_representative_image",
        lambda payload, **kw: {
            "filename": "Intel_Core_i5-12400_userurl.png",
            "upload_status": "uploaded",
            "provenance_status": "written",
        },
    )
    monkeypatch.setattr(photo_flow, "verify_wiki_file", lambda name: verified_info)
    monkeypatch.setattr("app.documents.candidates.verify_wiki_file", lambda name: verified_info)
    monkeypatch.setattr("app.images.upload.verify_wiki_file", lambda name: verified_info)

    uploaded = asyncio.run(
        _fn("upload_image_candidate")(
            registered["candidate_id"],
            prepared["page_title"],
            preparation_id=prepared["preparation_id"],
        )
    )
    assert uploaded["status"] == "verified", uploaded

    checked = validate(
        prepared,
        RICH_CPU_WIKITEXT,
        sources=[{"source_id": "s1", "kind": "review", "url": "https://review.example/12400"}],
    )
    assert checked["ready"] is True, checked["errors"]
    assert "|사진=Intel_Core_i5-12400_userurl.png" in checked["wikitext"]


def test_option_b_upload_user_image_uploads_chatgpt_attachment_and_fills_infobox(monkeypatch):
    _stub_tool_auth(monkeypatch)
    wiki = setup_document_wiki(monkeypatch)
    prepared = prepare(wiki)
    sample = png(640, 480)

    monkeypatch.setattr(
        "app.images.files.fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "image/png"}, sample),
    )
    provenance_seen = []

    def fake_upload(payload, **kw):
        provenance_seen.append(kw["provenance"])
        return {
            "filename": "Intel_Core_i5-12400_attached.png",
            "upload_status": "uploaded",
            "provenance_status": "written",
        }

    verified_info = {
        "status": "verified",
        "filename": "Intel_Core_i5-12400_attached.png",
        "mime": "image/png",
        "width": 640,
        "height": 480,
        "url": "https://wiki.test/images/Intel_Core_i5-12400_attached.png",
    }
    monkeypatch.setattr(photo_flow, "upload_representative_image", fake_upload)
    monkeypatch.setattr(photo_flow, "verify_wiki_file", lambda name: verified_info)
    monkeypatch.setattr("app.documents.candidates.verify_wiki_file", lambda name: verified_info)

    uploaded = asyncio.run(
        _fn("upload_user_image")(
            page_title=prepared["page_title"],
            photo=context.ChatGPTFile(
                download_url="https://files.openai.com/temp-photo.png",
                file_id="file_123",
                file_name="my-cpu.png",
            ),
            preparation_id=prepared["preparation_id"],
            description="직접 촬영한 제품 사진",
        )
    )
    assert uploaded["status"] == "verified", uploaded
    assert uploaded["filename"] == "Intel_Core_i5-12400_attached.png"
    assert provenance_seen[0]["reuse_basis_type"] == "user_owned"
    assert provenance_seen[0]["reuse_basis"] == "직접 촬영한 제품 사진"

    checked = validate(
        prepared,
        RICH_CPU_WIKITEXT,
        sources=[{"source_id": "s1", "kind": "official", "url": "https://intel.example/12400"}],
    )
    assert checked["ready"] is True, checked["errors"]
    assert "|사진=Intel_Core_i5-12400_attached.png" in checked["wikitext"]


def test_upload_user_image_rejects_corrupt_bytes(monkeypatch):
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(
        "app.images.files.fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "text/html"}, b"<html>bad</html>"),
    )
    result = asyncio.run(
        _fn("upload_user_image")(
            page_title="Intel Core i5-12400",
            photo=context.ChatGPTFile(
                download_url="https://files.openai.com/bad.png",
                file_id="file_bad",
                file_name="bad.png",
            ),
        )
    )
    assert result["status"] == "failed"
    assert result["error_code"] == "invalid_image"


def test_infobox_name_omitting_manufacturer_auto_normalizes_without_user_question(monkeypatch):
    wiki = setup_document_wiki(monkeypatch)
    prepared = prepare(
        wiki,
        title="Noctua NA-IS1-12 Sx2",
        product={"category": "accessory", "manufacturer": "Noctua", "model": "NA-IS1-12 Sx2"},
    )
    assert prepared["expected_infobox_name"] == "Noctua NA-IS1-12 Sx2"
    wikitext = """{{잡템
|이름=NA-IS1-12 Sx2
|제조사=Noctua
|종류=흡기용 팬 스페이서
}}
== 개요 ==
Noctua의 120 mm 흡기용 팬 스페이서 세트다.
"""
    checked = validate(
        prepared,
        wikitext,
        sources=[
            {"source_id": "s1", "kind": "official", "url": "https://noctua.example/na-is1-12"}
        ],
    )
    assert checked["ready"] is True, checked
    assert checked["questions"] == []
    assert "|이름=Noctua NA-IS1-12 Sx2" in checked["wikitext"]
    assert "infobox_name_normalized" in {w["code"] for w in checked["warnings"]}

    # A genuinely different model still asks for user confirmation.
    wrong_model = wikitext.replace("NA-IS1-12 Sx2", "NA-IS1-14 Sx2")
    conflict = validate(
        prepared,
        wrong_model,
        sources=[
            {"source_id": "s1", "kind": "official", "url": "https://noctua.example/na-is1-12"}
        ],
    )
    assert conflict["outcome"] == "needs_user_input"
    assert conflict["questions"][0]["code"] == "product_identity_conflict"


def test_template_without_photo_param_inserts_body_thumbnail_instead_of_unsupported_field(
    monkeypatch,
):
    from app.documents import candidates as doc_candidates

    wiki = setup_document_wiki(monkeypatch)
    prepared = prepare(
        wiki,
        title="Noctua NA-IS1-12 Sx2",
        product={"category": "accessory", "manufacturer": "Noctua", "model": "NA-IS1-12 Sx2"},
    )
    monkeypatch.setattr(
        doc_candidates,
        "get_template_data",
        lambda name: {
            "params": {
                k: {}
                for k in (
                    "이름",
                    "버전",
                    "제조사",
                    "종류",
                    "구매처",
                    "설명1",
                    "설명2",
                    "설명3",
                    "정규화 사양",
                    "문서 상태",
                )
            }
        },
    )
    verified_info = {
        "status": "verified",
        "filename": "Noctua_NA-IS1-12_Sx2_e2a64f489d2a.jpg",
        "mime": "image/jpeg",
        "width": 1320,
        "height": 650,
        "url": "https://wiki.test/images/Noctua_NA-IS1-12_Sx2_e2a64f489d2a.jpg",
    }
    monkeypatch.setattr("app.documents.candidates.verify_wiki_file", lambda name: verified_info)
    monkeypatch.setattr(
        "app.documents.pipeline.selection_for_hash",
        lambda job_id: {
            "filename": "Noctua_NA-IS1-12_Sx2_e2a64f489d2a.jpg",
            "evidence_digest": "abc",
        },
    )
    wikitext = """{{잡템
|이름=Noctua NA-IS1-12 Sx2
|제조사=Noctua
|종류=흡기용 팬 스페이서
}}
== 개요 ==
Noctua의 120 mm 흡기용 팬 스페이서 세트다.
"""
    checked = validate(
        prepared,
        wikitext,
        sources=[
            {"source_id": "s1", "kind": "official", "url": "https://noctua.example/na-is1-12"}
        ],
    )
    assert checked["ready"] is True, checked["errors"]
    assert "|사진=" not in checked["wikitext"]
    assert (
        "[[파일:Noctua_NA-IS1-12_Sx2_e2a64f489d2a.jpg|섬네일|Noctua NA-IS1-12 Sx2]]"
        in checked["wikitext"]
    )
    assert "unsupported_field" not in {w["code"] for w in checked["warnings"]}


def test_compact_image_acquisition_deduplicates_resized_variants_and_marks_uploadable():
    from app.documents.compact import compact_image_acquisition

    raw = {
        "job_id": "imgjob_1",
        "product_id": "accessory:noctua:nais112sx2",
        "page_title": "Noctua NA-IS1-12 Sx2",
        "processing_status": "needs_review",
        "wiki_filename": "",
        "last_failure_reason": "rights_unverified",
        "search": {
            "stage_failures": {
                "official_page": [{"url": "https://noctua.at", "reason": "http_429"}]
            }
        },
        "candidates": [
            {
                "candidate_id": "discovered_small",
                "image_url": "https://i0.wp.com/review.example/noctua-na-is1-12-s2x-300x148.jpg?w=300&ssl=1",
                "source_page_url": "https://review.example/post",
                "file_status": "ready",
                "match_status": "verified",
                "rights_status": "needs_review",
                "quality_score": 50.0,
                "file_validation": {"width": 300, "height": 148, "mime": "image/jpeg"},
            },
            {
                "candidate_id": "discovered_large",
                "image_url": "https://i0.wp.com/review.example/noctua-na-is1-12-s2x.jpg?w=1320&ssl=1",
                "source_page_url": "https://review.example/post",
                "file_status": "ready",
                "match_status": "verified",
                "rights_status": "needs_review",
                "quality_score": 68.5,
                "file_validation": {"width": 1320, "height": 650, "mime": "image/jpeg"},
            },
        ],
    }
    slim = compact_image_acquisition(raw, limit=5)
    assert slim["total_candidates"] == 2
    assert slim["unique_candidates"] == 1
    assert len(slim["candidates"]) == 1
    top = slim["candidates"][0]
    assert top["candidate_id"] == "discovered_large"
    assert top["width"] == 1320 and top["height"] == 650
    assert top["rights_status"] == "attributed"
    assert top["uploadable"] is True
    assert slim["stage_failures"]["official_page"][0]["reason"] == "http_429"


def test_upload_filename_avoids_duplicating_product_name(monkeypatch):
    import base64
    from unittest.mock import MagicMock

    from app.integrations.mediawiki import uploads

    content = png(640, 480)
    site = MagicMock()
    site.upload.return_value = {"result": "Success", "filename": "Noctua_NA-IS1-12_Sx2_hash.png"}
    monkeypatch.setattr(uploads, "user_site", lambda cookies: site)
    monkeypatch.setattr(uploads, "_ensure_provenance", lambda *a, **kw: True)
    uploads.upload_representative_image(
        {
            "base64": base64.b64encode(content).decode(),
            "mime": "image/png",
            "filename": "noctua-na-is1-12-s2x.png",
        },
        page_title="Noctua NA-IS1-12 Sx2",
        task_id="t",
        wiki_cookies={"s": "x"},
        wiki_username="alice",
        provenance={
            "source_page_url": "https://review.example/post",
            "image_url": "https://review.example/noctua-na-is1-12-s2x.png",
            "rights_holder": "review.example",
            "reuse_basis_type": "product_source",
            "reuse_basis": "출처 표기",
            "rights_status": "attributed",
        },
    )
    uploaded_name = site.upload.call_args.kwargs["filename"]
    assert uploaded_name.startswith("Noctua_NA-IS1-12_Sx2_")
    assert "s2x" not in uploaded_name
