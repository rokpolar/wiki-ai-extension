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
