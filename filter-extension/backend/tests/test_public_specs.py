import json
from pathlib import Path

import pytest

import index_builder as index
from facets import build_field_plan, compute_facets, item_attributes
from product_specs import (
    canonical_tags,
    is_public_product,
    length_mm,
    normalize_product,
    prices,
)
from template_parse import parse_template_fields

PAGES = json.loads(
    (Path(__file__).parent / "fixtures/public-products.json").read_text()
)["pages"]
PUBLIC = {
    p["title"]: p["revisions"][0]["slots"]["main"]["content"]
    for p in PAGES
    if p.get("revisions")
}


def live_index(monkeypatch, template):
    titles = [
        title for title, wt in PUBLIC.items() if parse_template_fields(wt, {template})
    ]
    monkeypatch.setattr(index, "get_template_data", lambda _: None)
    monkeypatch.setattr(index, "get_template_redirect_names", lambda _: set())
    monkeypatch.setattr(index, "_gather_titles", lambda *args: titles)
    monkeypatch.setattr(index, "fetch_wikitext_batch", lambda _: (PUBLIC, {}))
    monkeypatch.setattr(index, "resolve_thumb_urls", lambda _: {})
    return index.build_group_index(template)


def test_actual_case_documents_have_correct_typed_dimensions(monkeypatch):
    group = live_index(monkeypatch, "Case")
    items = {it["title"]: it for it in group["items"]}
    mesh = items["SSUPD Meshlicious"]
    assert [
        (r["num"]["CPU 높이"], r["num"]["GPU 크기"]) for r in mesh["configurations"]
    ] == [(73, 332), (53, 336)]
    assert all(r["tags"]["GPU 배플"] == ["미포함"] for r in mesh["configurations"])
    dan = items["DAN C4-SFX"]["num"]
    assert (dan["GPU 크기"], dan["GPU 높이"], dan["GPU 너비"], dan["GPU 슬롯"]) == (
        336,
        138,
        72,
        3.7,
    )
    lp = items["LAOPENG LP-P6"]
    assert "GPU 크기" not in lp["num"] and lp["values"]["GPU 크기"] == []
    assert lp["display"]["GPU 크기"] == "미확인"
    assert lp["details"]["GPU 크기"] == "4060LP/5060LP"
    assert next(f for f in group["facets"] if f["field"] == "GPU 크기")["max"] < 4060


def test_actual_cpu_is_ddr5_and_449_is_usd_not_won(monkeypatch):
    group = live_index(monkeypatch, "CPU")
    item = next(it for it in group["items"] if "7800X3D" in it["title"])
    assert item["tags"]["메모리 호환"] == ["DDR5"]
    assert "2채널" in item["details"]["메모리 호환"]
    assert "출시가격" not in item["num"]
    assert item["prices"][0]["amount"] == 449 and item["prices"][0]["currency"] == "USD"
    price_key = item["prices"][0]["field"]
    assert item["num"][price_key] == 449
    assert next(f for f in group["facets"] if f["field"] == price_key)["unit"] == "USD"
    assert not any(
        "testcpu" in it["title"].casefold() or it["title"] == "테스트"
        for it in group["items"]
    )
    assert group["total"] == 2


@pytest.mark.parametrize(
    "raw",
    ["4060LP/5060LP", "3.7 Slot", "RTX 4090", "138 mm height, 72 mm width", "73/53"],
)
def test_length_does_not_use_models_slots_or_an_unlabelled_axis(raw):
    assert length_mm(raw, "length") is None


def test_unknown_configuration_labels_are_not_combined_into_a_scalar():
    normalized = normalize_product(
        "Case",
        {
            "CPU 높이": "SFX 구성: 높이 70mm / ATX 구성: 높이 40mm",
            "GPU 크기": "SFX 구성: 길이 200mm / ATX 구성: 길이 300mm",
        },
    )
    assert "CPU 높이" not in normalized["num"] and "GPU 크기" not in normalized["num"]


def test_no_axis_guess_from_overall_gpu_dimensions():
    n = normalize_product("GPU", {"크기": "300 × 140 × 60 mm"})
    assert "GPU 길이" not in n["num"]


def test_canonical_aliases_are_explicit_and_keep_distinct_standards():
    assert (
        canonical_tags("제조사", "인텔")
        == canonical_tags("제조사", "Intel")
        == ["Intel"]
    )
    assert canonical_tags("메모리 호환", "LPDDR5X / DDR5 UDIMM / GDDR5") == [
        "LPDDR5X",
        "DDR5",
        "GDDR5",
    ]
    assert canonical_tags("메모리 호환", "DDR4 미지원; DDR5 지원") == ["DDR5"]
    assert canonical_tags("메모리 호환", "DDR50") == []
    assert canonical_tags("메인보드 호환", "mITX / Mini-ITX") == ["Mini-ITX"]
    assert canonical_tags(
        "메인보드 호환", "Mini ITX, mini-itx, mATX, Mini-DTX, DTX, Deep-ITX"
    ) == ["Mini-ITX", "microATX", "Mini-DTX", "DTX", "Deep-ITX"]


def test_prices_preserve_currency_basis_and_date_without_exchange_rates():
    usd = prices("449 USD (2023년 4월 6일, 출시 발표 가격)", "출시가격")[0]
    won = prices("599,000원", "출시가격")[0]
    msrp = prices("449 USD MSRP", "출시가격")[0]
    assert usd["field"] != won["field"] and usd["field"] != msrp["field"]
    assert usd["date"] == "2023년 4월 6일"
    assert prices("449 (통화 미확인)", "가격") == []
    assert prices("us$449", "출시가격")[0]["currency"] == "USD"


def test_test_categories_are_excluded_but_real_product_names_are_kept():
    assert not is_public_product("실험 CPU", "{{CPU}}[[분류:테스트 문서]]")
    assert is_public_product("Open Testbench")


def test_case_facet_and_card_values_use_the_same_normalization():
    fields = parse_template_fields(PUBLIC["SSUPD Meshlicious"], {"Case"})
    n = normalize_product("Case", fields)
    item = {"fields": n["fields"], "normalized": n}
    plan = build_field_plan(None, [item], index.load_override("Case"), template="Case")
    attrs = item_attributes(plan, item["fields"], n)
    facet = next(f for f in compute_facets(plan, [item]) if f["field"] == "CPU 높이")
    assert attrs["num"]["CPU 높이"] == facet["max"] == 73
    assert attrs["values"]["CPU 높이"] == [53, 73]
    assert facet["min"] == 53
    gpu = next(f for f in compute_facets(plan, [item]) if f["field"] == "GPU 크기")
    assert (gpu["min"], gpu["max"]) == (332, 336)
