"""V2.1 automatic server-side infobox normalization and RAG/filter projection validity."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.mcp_server.tools.wiki_pages import template_detail
from app.products.wiki_record import read as read_wiki_record
from app.wiki.pages import get_page_for_edit, save_page
from tests.support.v2_wiki import CASE_TEMPLATEDATA, SESSION, install


@pytest.fixture
def wiki(monkeypatch):
    return install(monkeypatch)


def _read_rag_record(wiki, title: str, category: str) -> dict:
    snapshot = SimpleNamespace(wikitext=wiki.text(title), revision_id=wiki.latest(title))
    return read_wiki_record(snapshot, {"category": category})


def test_create_case_auto_formats_and_produces_rag_valid_projection(wiki):
    wikitext = (
        "{{Case\n"
        "|이름=FormD T1\n"
        "|제조사=FormD\n"
        "|부피=9.95L\n"
        "|사이즈=135 × 335 × 220 mm (W×D×H)\n"
        "|CPU 높이=기본: 최대 53mm\n"
        "|GPU 크기=기본: 길이 325mm, 두께 65mm\n"
        "|파워서플라이 호환=SFX, SFX-L\n"
        "}}\n"
        "== 개요 ==\n소형 ITX 케이스.\n"
    )
    result = save_page(session=SESSION, page_title="FormD T1", wikitext=wikitext)
    assert result["saved"] and result["projection_updated"] is True
    assert any(w["code"] == "infobox_auto_formatted" for w in result["warnings"])

    saved = wiki.text("FormD T1")
    assert "|부피=9.95 L\n" in saved
    assert "|CPU 높이=기본: 최대 53 mm\n" in saved
    assert "|GPU 크기=기본: 길이 325 mm, 두께 65 mm\n" in saved

    parsed = _read_rag_record(wiki, "FormD T1", "case")
    assert parsed["projection_valid"] is True
    assert parsed["record"]["fields"]["volume"] == {"value": 9.95, "unit": "L", "source_ids": []}
    assert parsed["record"]["fields"]["dimensions"]["axes"] == {
        "W": 135.0,
        "D": 335.0,
        "H": 220.0,
    }
    assert parsed["record"]["configurations"] == [
        {
            "name": "기본",
            "condition": "",
            "cpu_cooler_max_height": {"value": 53, "unit": "mm", "source_ids": []},
            "gpu_max_length": {"value": 325, "unit": "mm", "source_ids": []},
            "gpu_max_thickness": {"value": 65, "unit": "mm", "source_ids": []},
        }
    ]
    assert [item["value"] for item in parsed["record"]["fields"]["psu_support"]["items"]] == [
        "sfx",
        "sfx_l",
    ]


def test_loose_rules_warn_on_unparseable_row_without_blocking_other_facts(wiki):
    wikitext = (
        "{{Case\n"
        "|이름=FormD T1\n"
        "|제조사=FormD\n"
        "|사이즈=대충 작음\n"
        "|부피=9.95L\n"
        "}}\n"
        "== 개요 ==\n소형 케이스.\n"
    )
    result = save_page(session=SESSION, page_title="FormD T1", wikitext=wikitext)
    assert result["saved"] and result["projection_updated"] is True
    hint = next(w for w in result["warnings"] if w["code"] == "infobox_format_hint")
    assert hint["field"] == "사이즈"
    assert hint["raw_value"] == "대충 작음"
    assert "W×D×H" in hint["message"]

    parsed = _read_rag_record(wiki, "FormD T1", "case")
    assert parsed["projection_valid"] is True
    assert parsed["record"]["fields"]["volume"] == {"value": 9.95, "unit": "L", "source_ids": []}
    assert "dimensions" not in parsed["record"]["fields"]


def test_editing_infobox_and_photo_only_both_keep_projection_valid(wiki):
    initial = (
        "{{Case\n"
        "|이름=Fractal Design Terra\n"
        "|제조사=Fractal Design\n"
        "|부피=10.4 L\n"
        "}}\n"
        "== 개요 ==\n소형 케이스.\n"
    )
    created = save_page(session=SESSION, page_title="Fractal Design Terra", wikitext=initial)
    assert created["saved"]
    first_parsed = _read_rag_record(wiki, "Fractal Design Terra", "case")
    assert first_parsed["projection_valid"] is True
    product_id = first_parsed["record"]["product_id"]
    assert product_id == "case:fractaldesign:terra"

    # Edit an infobox value -> display_hash refreshes and product_id stays.
    read = get_page_for_edit("Fractal Design Terra", wiki_cookies={})
    edited = save_page(
        session=SESSION,
        page_title="Fractal Design Terra",
        wikitext=read["wikitext"].replace("|부피=10.4 L", "|부피=10.5 L"),
        base_revision_id=read["revision_id"],
    )
    assert edited["saved"]
    after_edit = _read_rag_record(wiki, "Fractal Design Terra", "case")
    assert after_edit["projection_valid"] is True
    assert after_edit["record"]["product_id"] == product_id
    assert after_edit["record"]["fields"]["volume"]["value"] == 10.5

    # Photo-only edit inserts |사진= and refreshes display_hash -> still projection_valid!
    wiki.files.add("Terra.jpg")
    photo = save_page(
        session=SESSION,
        page_title="Fractal Design Terra",
        photo_filename="Terra.jpg",
        base_revision_id=edited["revision_id"],
    )
    assert photo["saved"]
    after_photo = _read_rag_record(wiki, "Fractal Design Terra", "case")
    assert after_photo["projection_valid"] is True
    assert after_photo["infobox_fields"]["사진"] == "Terra.jpg"
    assert after_photo["record"]["fields"]["volume"]["value"] == 10.5

    # Prose-only section edit leaves the valid projection intact.
    sec = save_page(
        session=SESSION,
        page_title="Fractal Design Terra",
        section_title="개요",
        wikitext="알루미늄 소형 케이스.",
        base_revision_id=photo["revision_id"],
    )
    assert sec["saved"] and "projection_updated" not in sec
    after_sec = _read_rag_record(wiki, "Fractal Design Terra", "case")
    assert after_sec["projection_valid"] is True


def test_multi_revision_page_produces_valid_projection(wiki):
    wikitext = (
        "{{Case\n"
        "|이름=FormD T1\n"
        "|버전=v2.0\n"
        "|제조사=FormD\n"
        "|부피=9.95 L\n"
        "}}\n"
        "{{Case\n"
        "|이름=FormD T1\n"
        "|버전=v2.1\n"
        "|제조사=FormD\n"
        "|부피=9.95 L\n"
        "|재질=알루미늄\n"
        "}}\n"
        "== 개요 ==\n두 리비전.\n"
    )
    result = save_page(session=SESSION, page_title="FormD T1", wikitext=wikitext)
    assert result["saved"] and result["projection_updated"] is True
    parsed = _read_rag_record(wiki, "FormD T1", "case")
    assert parsed["projection_valid"] is True
    assert len(parsed["record"]["revisions"]) == 2
    assert parsed["record"]["fields"]["volume"]["value"] == 9.95
    assert parsed["record"]["revisions"][1]["fields"]["material"]["items"] == [
        {"value": "알루미늄"}
    ]


def test_ssd_edit_preserves_sku_rows_and_projection(wiki):
    skus = (
        '<nowiki>[{"sku":"MZ-V9P1T0","capacity_gb":1000,"read_mbs":7450,"write_mbs":6900},'
        '{"sku":"MZ-V9P2T0","capacity_gb":2000,"read_mbs":7450,"write_mbs":6900}]</nowiki>'
    )
    existing = (
        "{{SSD\n"
        "|이름=Samsung 990 PRO\n"
        "|제조사=Samsung\n"
        "|용량=1000 / 2000 GB\n"
        "|읽기/쓰기 속도=읽기 7450 MB/s / 쓰기 6900 MB/s\n"
        f"|SKU 사양={skus}\n"
        "}}\n"
        "== 개요 ==\nNVMe SSD.\n"
    )
    wiki.put("Samsung 990 PRO", existing, "Alice")
    read = get_page_for_edit("Samsung 990 PRO", wiki_cookies={})
    assert "SKU 사양" in read["hidden_params_omitted"]

    edited = save_page(
        session=SESSION,
        page_title="Samsung 990 PRO",
        wikitext=read["wikitext"].replace("NVMe SSD.", "PCIe 4.0 NVMe SSD."),
        base_revision_id=read["revision_id"],
    )
    assert edited["saved"]
    parsed = _read_rag_record(wiki, "Samsung 990 PRO", "ssd")
    assert parsed["projection_valid"] is True
    assert [row["sku"] for row in parsed["record"]["skus"]] == ["MZ-V9P1T0", "MZ-V9P2T0"]
    assert parsed["record"]["fields"]["read_speed"]["value"] == 7450.0


def test_get_wiki_template_includes_compact_format_hints(monkeypatch):
    monkeypatch.setattr(
        "app.mcp_server.tools.wiki_pages.get_template_data",
        lambda name: CASE_TEMPLATEDATA if name == "Case" else {},
    )
    case = template_detail("Case")
    assert case["params"]["부피"]["unit"] == "L"
    assert "W×D×H" in case["params"]["사이즈"]["format_hint"]
    assert "SFX-L" in case["params"]["파워서플라이 호환"]["allowed_values"]
    assert "기본:" in case["params"]["CPU 높이"]["format_hint"]
    assert "정규화 사양" not in case["params"]
    assert "SKU 사양" not in case["params"]

    gpu = template_detail("GPU")
    assert "16 GB GDDR6X" in gpu["params"]["메모리"]["format_hint"]
    assert "NVIDIA" in gpu["params"]["칩셋제조사"]["allowed_values"]
