"""An SSD family sold in several capacities keeps each capacity's specs as a SKU."""

import json

from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.applicability import coverage
from app.products.contract import example_record
from app.products.memory import SKU_PARAM, load_sku_rows
from app.products.projection import PARAMETER, load_projection
from app.products.record import normalize_record
from app.products.wiki_record import read

SKUS = [
    (1000, 11700, 9500, 600, 179.99),
    (2000, 12400, 11800, 1200, 339.99),
    (4000, 12400, 11800, 2400, 599.99),
]


def family(heatsinks=(False, False, False)):
    record = example_record("ssd")
    record["fields"].pop("capacity", None)
    record["skus"] = [
        {
            "sku": f"CT{gb // 1000}000T700SSD{'5' if hs else '3'}",
            "capacity_gb": gb,
            "read_mbs": read_,
            "write_mbs": write,
            "endurance_tbw": tbw,
            "heatsink": hs,
            "price_amount": price,
            "price_currency": "USD",
            "price_region": "US",
            "price_as_of": "2023-05",
            "source_ids": ["s1"],
        }
        for (gb, read_, write, tbw, price), hs in zip(SKUS, heatsinks, strict=True)
    ]
    return record


def page_text(box):
    return "{{SSD\n" + "\n".join(f"|{k}={v}" for k, v in box.items()) + "\n}}\n본문."


def test_a_family_shows_each_capacity_speed_and_endurance_from_its_skus():
    result = normalize_record(family())
    assert result["ok"], result["errors"]
    box = result["infobox_fields"]
    assert box["용량"] == "1000 / 2000 / 4000 GB"
    assert box["내구성"] == "600 / 1200 / 2400 TBW"
    assert box["읽기/쓰기 속도"] == "읽기 11700 / 12400 MB/s / 쓰기 9500 / 11800 MB/s"
    assert box["방열판 여부"] == "아니요"
    rows = load_sku_rows(box[SKU_PARAM])
    assert [r["capacity_gb"] for r in rows] == [1000, 2000, 4000]
    assert (rows[0]["price_amount"], rows[0]["price_currency"]) == (179.99, "USD")


def test_a_mixed_heatsink_stays_per_sku_and_counts_as_stated():
    record = family((False, True, True))
    box = normalize_record(record)["infobox_fields"]
    assert "방열판 여부" not in box
    gaps = coverage(record)
    for row in ("용량", "읽기/쓰기 속도", "내구성", "방열판 여부", "출시가격"):
        assert row not in gaps["core"] + gaps["recommended"], row


def test_the_page_reads_back_with_its_skus():
    result = normalize_record(family())
    text = page_text(result["infobox_fields"])
    back = read(PageSnapshot("Crucial T700", True, 1, "t", text, "u"), {"category": "ssd"})
    assert back["projection_valid"], back.get("unresolved_fields")
    assert [s["capacity_gb"] for s in back["record"]["skus"]] == [1000, 2000, 4000]
    stored = load_projection(result["infobox_fields"][PARAMETER])
    assert len(stored["skus"]) == 3 and stored["skus"][1]["write_mbs"] == 11800


def test_a_single_capacity_drive_is_unchanged():
    record = example_record("ssd")
    box = normalize_record(record)["infobox_fields"]
    assert SKU_PARAM not in box
    assert box["용량"].endswith("GB") and "/" not in box["용량"]


def test_a_sku_row_must_use_ssd_keys():
    record = family()
    record["skus"][0]["speed_mts"] = [6000]
    errors = normalize_record(record)["errors"]
    assert any("skus" in json.dumps(e, ensure_ascii=False) for e in errors)


def test_written_family_rows_read_as_sets_and_skus():
    skus = normalize_record(family())["infobox_fields"][SKU_PARAM]
    text = page_text(
        {
            "이름": "Crucial T700",
            "제조사": "Crucial",
            "용량": "1000 / 2000 / 4000 GB",
            "읽기/쓰기 속도": "읽기 11700 / 12400 MB/s / 쓰기 9500 / 11800 MB/s",
            "내구성": "600 / 1200 / 2400 TBW",
            SKU_PARAM: skus,
        }
    )
    record = read(PageSnapshot("Crucial T700", True, 2, "t", text, "u"), {"category": "ssd"})[
        "record"
    ]
    fields = record["fields"]
    assert fields["capacity_gb"]["items"] == [1000, 2000, 4000]
    assert fields["endurance_tbw"]["items"] == [600, 1200, 2400]
    assert len(record["skus"]) == 3
    # Without a projection, every stated row and SKU still counts for coverage.
    gaps = coverage({**record, "category": "ssd"})
    assert "용량" not in gaps["core"]
    assert "출시가격" not in gaps["recommended"]


def test_a_family_list_row_is_resolved_without_a_projection():
    text = page_text({"이름": "Crucial T700", "제조사": "Crucial", "용량": "1000 / 2000 GB"})
    back = read(PageSnapshot("Crucial T700", True, 3, "t", text, "u"), {"category": "ssd"})
    assert back["unresolved_fields"] == []
    assert back["record"]["fields"]["capacity_gb"]["items"] == [1000, 2000]
    # A row no shared field reads is still reported.
    text = page_text({"이름": "Crucial T700", "제조사": "Crucial", "용량": "많음"})
    back = read(PageSnapshot("Crucial T700", True, 4, "t", text, "u"), {"category": "ssd"})
    assert {u["field"] for u in back["unresolved_fields"]} == {"capacity", "capacity_gb"}


def test_the_projection_holds_the_family_facts_the_infobox_shows():
    record = family()
    # A scalar left beside the SKUs is not kept as the family's capacity.
    record["fields"]["capacity"] = {"value": 2000.0, "unit": "GB", "source_ids": ["s1"]}
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    fields = load_projection(result["infobox_fields"][PARAMETER])["fields"]
    assert "capacity" not in fields
    assert fields["capacity_gb"]["items"] == [1000, 2000, 4000]
    assert fields["endurance_tbw"]["items"] == [600, 1200, 2400]
    assert fields["read_speeds"]["items"] == [11700, 12400]
    assert fields["write_speeds"]["items"] == [9500, 11800]
    assert fields["heatsink"]["value"] is False


def test_a_field_heatsink_is_dropped_when_the_skus_disagree():
    record = family((False, True, True))
    record["fields"]["heatsink"] = {"value": True, "source_ids": ["s1"]}
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert "방열판 여부" not in result["infobox_fields"]
    assert "heatsink" not in load_projection(result["infobox_fields"][PARAMETER])["fields"]


def test_a_spec_some_sku_leaves_out_is_neither_shown_nor_counted():
    record = family()
    for sku in record["skus"][1:]:
        del sku["endurance_tbw"]
    box = normalize_record(record)["infobox_fields"]
    assert "내구성" not in box
    assert "내구성" in coverage(record)["recommended"] + coverage(record)["core"]


def test_a_price_without_its_currency_region_and_date_is_not_stated():
    record = family()
    for sku in record["skus"]:
        del sku["price_currency"]
    gaps = coverage(record)
    assert "출시가격" in gaps["core"] + gaps["recommended"]


def test_a_cited_single_capacity_stays_a_quantity():
    text = page_text(
        {"이름": "X", "제조사": "Y", "용량": "2000 GB<ref>https://example.com/a/b</ref>"}
    )
    fields = read(PageSnapshot("X", True, 5, "t", text, "u"), {"category": "ssd"})["record"][
        "fields"
    ]
    assert "capacity_gb" not in fields


def test_the_sku_row_format_check_keeps_its_escapes():
    from app.products.format_contract import canonical_param
    from app.products.memory import sku_param

    written = sku_param([{"sku": "A|B{{x}}<t>", "capacity_gb": 1000}])
    assert canonical_param("ssd", SKU_PARAM, written) == written
    assert "|" not in written and "{{" not in written and "<" not in written


def test_a_thousands_separator_in_a_speed_is_a_format_problem_not_a_crash():
    import pytest

    from app.products.format_contract import canonical_param
    from app.products.values import ValueProblem

    with pytest.raises(ValueProblem):
        canonical_param("ssd", "읽기/쓰기 속도", "읽기 7,450 MB/s / 쓰기 6,900 MB/s")


def test_a_sku_with_its_own_scoped_source_still_validates():
    record = family((False, False, True))
    record["sources"].append(
        {
            **record["sources"][0],
            "source_id": "s2",
            "applies_to": {"model": "Example Model", "variant": "Heatsink"},
        }
    )
    record["skus"][2]["option"] = "Heatsink"
    record["skus"][2]["source_ids"] = ["s2"]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert SKU_PARAM in result["infobox_fields"]


def test_a_sku_that_states_nothing_keeps_the_family_facts():
    record = example_record("ssd")
    capacity = record["fields"]["capacity"]
    record["skus"] = [{"sku": "EX-2TB", "source_ids": ["s1"]}]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    stored = load_projection(result["infobox_fields"][PARAMETER])["fields"]
    assert stored["capacity"]["value"] == capacity["value"]
    assert "용량" in result["infobox_fields"]


def test_an_unknown_beside_the_skus_is_replaced_by_what_they_state():
    record = family()
    record["fields"]["capacity"] = {"state": "unknown"}
    record["fields"]["capacity_gb"] = {"state": "not_applicable"}
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    stored = load_projection(result["infobox_fields"][PARAMETER])["fields"]
    assert "capacity" not in stored
    assert stored["capacity_gb"]["items"] == [1000, 2000, 4000]
    assert result["infobox_fields"]["용량"] == "1000 / 2000 / 4000 GB"


def test_a_source_only_sku_edit_moves_the_family_citation():
    first = normalize_record(family())
    record = load_projection(first["infobox_fields"][PARAMETER])
    record = {**record, "category": "ssd", **record["identity"]}
    record["sources"] = [{**family()["sources"][0], "source_id": "s2"}]
    for sku in record["skus"]:
        sku["source_ids"] = ["s2"]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    stored = load_projection(result["infobox_fields"][PARAMETER])["fields"]
    assert stored["capacity_gb"]["source_ids"] == ["s2"]


def test_ssd_skus_on_a_revision_page_are_refused():
    record = family()
    record["revisions"] = [{"name": "Rev. A", "fields": {}}, {"name": "Rev. B", "fields": {}}]
    result = normalize_record(record)
    assert not result["ok"]
    assert any(e.get("path") == "$.skus" for e in result["errors"])


def test_a_parenthetical_or_a_separator_is_not_a_family_list():
    from app.products.rows import read_rows

    text = page_text({"이름": "X", "제조사": "Y", "용량": "2000 GB (PCIe 4.0/5.0)"})
    back = read(PageSnapshot("X", True, 6, "t", text, "u"), {"category": "ssd"})
    assert "capacity_gb" not in back["record"]["fields"]
    text = page_text({"이름": "X", "제조사": "Y", "용량": "1,000 GB"})
    back = read(PageSnapshot("X", True, 7, "t", text, "u"), {"category": "ssd"})
    assert "capacity_gb" not in back["record"]["fields"]
    assert read_rows is not None


def test_the_normalized_record_carries_the_family_facts():
    # The document pipeline projects normalized_record["fields"], not the rendered facts.
    result = normalize_record(family((False, True, True)))
    fields = result["normalized_record"]["fields"]
    assert fields["capacity_gb"]["items"] == [1000, 2000, 4000]
    assert fields["read_speeds"]["items"] == [11700, 12400]
    assert "heatsink" not in fields
    again = normalize_record(result["normalized_record"])
    assert again["ok"], again["errors"]
    assert again["infobox_fields"] == result["infobox_fields"]


def test_a_validated_family_page_stores_its_family_facts():
    from app.documents import candidates
    from app.products.memory import sku_param, sku_rows

    rows = sku_rows(family((False, True, True)), "ssd")
    text = page_text(
        {
            "이름": "Crucial T700",
            "제조사": "Crucial",
            "용량": "1000 / 2000 / 4000 GB",
            "읽기/쓰기 속도": "읽기 11700 / 12400 MB/s / 쓰기 9500 / 11800 MB/s",
            "내구성": "600 / 1200 / 2400 TBW",
            SKU_PARAM: sku_param(rows),
        }
    )
    source = {
        "source_id": "s1",
        "kind": "review",
        "url": "https://example.com/t700",
        "checked_at": "2026-11-24",
        "read_status": "observed",
        "locator": "Specifications",
        "applies_to": {"model": "T700"},
        "evidence": "1TB 2TB 4TB; read 11,700 / 12,400; write 9,500 / 11,800; 600 / 1,200 / 2,400 TBW.",
        "targets": ["infobox:용량", "infobox:읽기/쓰기 속도", "infobox:내구성", "infobox:SKU 사양"],
    }
    result = candidates.validate(
        "Crucial T700",
        text,
        # The body is unchanged, so only the infobox needs evidence.
        PageSnapshot("Crucial T700", True, 8, "t", "본문.", "u"),
        product={"category": "ssd", "manufacturer": "Crucial", "model": "T700"},
        sources=[source],
    )
    assert not result["errors"], result["errors"]
    saved = read(
        PageSnapshot("Crucial T700", True, 9, "t", result["wikitext"], "u"), {"category": "ssd"}
    )
    assert saved["projection_valid"]
    fields = saved["record"]["fields"]
    assert fields["capacity_gb"]["items"] == [1000, 2000, 4000]
    assert fields["write_speeds"]["items"] == [9500, 11800]
    assert fields["endurance_tbw"]["items"] == [600, 1200, 2400]
