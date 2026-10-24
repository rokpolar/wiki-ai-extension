"""The corpus survives publication errors and roundtrips through linked exports."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from app.cli import export_dataset
from app.collection import dataset


def record(model="9700X", cores=8):
    return {
        "product_id": "cpu:amd:" + model,
        "category": "cpu",
        "manufacturer": "AMD",
        "model": model,
        "hardware_revision": "B1",
        "variant": "boxed",
        "fields": {
            "cores": {"value": cores, "unit": "cores", "source_ids": ["retailer"]},
            "boost_clock": {"state": "unknown"},
            "base_clock": {"state": "unknown"},
        },
        "sources": [
            {
                "source_id": "retailer",
                "url": "https://shop.example/item",
                "kind": "retailer",
                "checked_at": "2026-10-23",
                "locator": "spec table",
                "applies_to": {"model": model},
            }
        ],
        "configurations": [
            {
                "name": "Eco",
                "condition": "65 W",
                "power": {"value": 65, "unit": "W", "source_ids": ["retailer"]},
            }
        ],
        "revisions": [
            {"name": "B2", "fields": {"cores": {"value": cores, "source_ids": ["retailer"]}}}
        ],
        "source_conflicts": [
            {
                "field": "fields.boost_clock",
                "source_ids": ["retailer"],
                "details": "market variant unclear",
            }
        ],
    }


def capture(
    owner="alice",
    rec=None,
    text='== 개요 ==\n제품 설명.<ref name="retailer"/>\n\n== 특징 ==\n두 번째 문단.',
    **kwargs,
):
    rec = rec or record()
    return dataset.capture(owner, rec["product_id"], rec, text, **kwargs)


def test_snapshot_is_durable_idempotent_private_and_immutable():
    first = capture()
    assert capture() == first
    dataset.finish(
        "alice",
        first["snapshot_id"],
        {"outcome": "blocked", "error_code": "wiki_timeout"},
        photo={"reason": "remote_403"},
    )
    second = capture(rec=record(cores=9))
    assert second["snapshot_id"] != first["snapshot_id"]
    old = dataset.export_rows("alice", latest_only=False)
    assert len(old["products"]) == 2
    assert old["products"][0]["record_json"]["fields"]["cores"]["value"] == 8
    assert len(dataset.export_rows("alice")["products"]) == 1
    assert not dataset.export_rows("bob")["products"]
    with pytest.raises(ValueError, match="not_found"):
        dataset.finish("bob", first["snapshot_id"], {"published": True, "revision_id": 3})
    assert dataset.photo_backfill("alice")[0]["reason"] == "remote_403"


def test_actual_publication_and_photo_are_independently_counted():
    snapshot = capture()
    a = dataset.finish(
        "alice",
        snapshot["snapshot_id"],
        {"published": True, "draft_id": "d1", "revision_id": 0},
        photo={"included": True, "verified": False},
    )
    assert a["publication_verified"] is False
    assert a["photo_pending"] is True
    b = dataset.finish(
        "alice", snapshot["snapshot_id"], {"published": True, "draft_id": "d1", "revision_id": 100}
    )
    assert b["publication_verified"] is True
    assert dataset.status("alice")["published"] == 1
    assert dataset.status("alice")["photo_included"] == 0
    dataset.finish(
        "alice",
        snapshot["snapshot_id"],
        {"published": True, "revision_id": 101},
        photo={"included": True, "verified": True, "filename": "File:9700X.jpg"},
    )
    assert not dataset.photo_backfill("alice")
    assert dataset.status("alice")["photo_included"] == 1


def test_retries_and_parallel_capture_do_not_duplicate_snapshots_or_outcomes():
    with ThreadPoolExecutor(max_workers=3) as executor:
        snapshots = list(executor.map(lambda _: capture(), range(8)))
    assert len({s["snapshot_id"] for s in snapshots}) == 1
    sid = snapshots[0]["snapshot_id"]
    with ThreadPoolExecutor(max_workers=3) as executor:
        outcomes = list(
            executor.map(
                lambda _: dataset.finish("alice", sid, {"published": True, "revision_id": 88}),
                range(8),
            )
        )
    assert len({r["outcome_id"] for r in outcomes}) == 1
    assert len(dataset.export_rows("alice")["results"]) == 1


def test_fact_paragraph_source_ids_and_conditions_are_linked_across_versions(tmp_path):
    first = capture()
    a = dataset.export_rows("alice")
    second = capture(rec=record(cores=9))
    b = dataset.export_rows("alice")
    assert first["snapshot_id"] != second["snapshot_id"]
    assert a["facts"][0]["fact_id"] == b["facts"][0]["fact_id"]
    assert a["body"][0]["paragraph_id"] == b["body"][0]["paragraph_id"]
    sources = {s["source_id"] for s in b["sources"]}
    assert (
        sources
        == set(next(f for f in b["facts"] if f["path"] == "fields.cores")["source_ids"])
        == set(b["body"][0]["source_ids"])
    )
    assert any(f["condition"].get("condition") == "65 W" for f in b["facts"])
    assert any(f["state"] == "unknown" for f in b["facts"])
    assert any(f["state"] == "conflicted" for f in b["facts"])
    output = tmp_path / "corpus.jsonl"
    dataset.export_jsonl("alice", output)
    exported = [json.loads(line) for line in output.read_text().splitlines()]
    product = next(r for r in exported if r["entity"] == "products")
    assert product["record_json"] == record(cores=9)
    assert {r["snapshot_id"] for r in exported} == {second["snapshot_id"]}


def test_xlsx_six_sheets_exact_data_no_formula_injection_and_long_values(tmp_path):
    rec = record()
    rec["model"] = '=HYPERLINK("https://invalid","injection")'
    long_text = "한글 & < > 사진🙂 " * 4000
    capture(rec=rec, text=long_text)
    output = tmp_path / "corpus.xlsx"
    counts = dataset.export_xlsx("alice", output)
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(output) as archive:
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        assert [s.get("name") for s in workbook.findall("s:sheets/s:sheet", ns)] == list(counts)
        sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        rows = sheet.findall("s:sheetData/s:row", ns)

        def cells(row):
            result = [None] * len(list(rows[0]))
            for cell in row:
                letters = "".join(c for c in cell.get("r") if c.isalpha())
                index = 0
                for letter in letters:
                    index = index * 26 + ord(letter) - 64
                text = cell.find("s:is/s:t", ns)
                result[index - 1] = text.text if text is not None else cell.find("s:v", ns).text
            return result

        headers = cells(rows[0])
        body_index = headers.index("body_wikitext")
        assert "".join(cells(row)[body_index] for row in rows[1:]) == long_text
        assert cells(rows[1])[headers.index("model")] == rec["model"]
        assert not sheet.findall(".//s:f", ns)
    try:
        import openpyxl  # optional independent reader, not used by production authoring
    except ImportError:
        return
    workbook = openpyxl.load_workbook(output, read_only=True)
    assert workbook.sheetnames == list(counts)
    assert list(workbook["products"].values)[1][4] == rec["model"]


def test_cli_exports_filters_status_and_prevents_accidental_overwrite(
    tmp_path, monkeypatch, capsys
):
    capture()
    capture(rec=record("9800X3D"))
    path = tmp_path / "data.jsonl"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "export_dataset",
            "--owner",
            "alice",
            "--output",
            str(path),
            "--product-id",
            "cpu:amd:9700X",
        ],
    )
    export_dataset.main()
    assert json.loads(capsys.readouterr().out)["counts"]["products"] == 1
    assert {json.loads(line)["product_id"] for line in path.read_text().splitlines()} == {
        "cpu:amd:9700X"
    }
    with pytest.raises(SystemExit):
        export_dataset.main()
    monkeypatch.setattr(sys, "argv", ["export_dataset", "--owner", "alice"])
    export_dataset.main()
    assert json.loads(capsys.readouterr().out)["products"] == 2


def test_late_previous_submission_cannot_reset_current_photo_backfill():
    old = capture()
    new = capture(rec=record(cores=9))
    dataset.finish(
        "alice",
        new["snapshot_id"],
        {"published": True, "revision_id": 201},
        photo={"included": True, "verified": True, "filename": "CPU.jpg"},
    )
    dataset.finish(
        "alice", old["snapshot_id"], {"outcome": "blocked"}, photo={"reason": "old_error"}
    )
    assert not dataset.photo_backfill("alice")
    assert (
        dataset.photo_backfill("alice", status="complete")[0]["snapshot_id"] == new["snapshot_id"]
    )


def test_invalid_research_remains_exportable_before_schema_validation(tmp_path):
    invalid = {
        "product_id": "cpu:amd:x",
        "fields": ["invalid"],
        "sources": None,
        "configurations": "bad",
        "skus": [False],
        "source_conflicts": [None],
    }
    result = dataset.capture(
        "alice", invalid["product_id"], invalid, "observed fact", {"mode": "publish"}
    )
    dataset.finish("alice", result["snapshot_id"], {"error_code": "validation_failed"})
    rows = dataset.export_rows("alice")
    assert rows["products"][0]["record_json"] == invalid
    assert rows["products"][0]["metadata"]["mode"] == "publish"
    assert dataset.status("alice")["data_only"] == 1
    dataset.export_xlsx("alice", tmp_path / "invalid-research.xlsx")


def test_conflicted_optional_fact_never_exports_as_asserted_including_revisions():
    rec = record()
    rec["fields"]["boost_clock"] = {"value": 5.5, "unit": "GHz", "source_ids": ["retailer"]}
    rec["revisions"][0]["fields"]["boost_clock"] = {
        "value": 5.4,
        "unit": "GHz",
        "source_ids": ["retailer"],
    }
    rec["source_conflicts"] = [
        {
            "field": "$.fields.boost_clock",
            "severity": "optional",
            "details": "retail packaging differs",
            "source_ids": ["retailer"],
            "alternatives": [{"value": 5.2, "unit": "GHz", "source_ids": ["retailer"]}],
        },
        {
            "field": "revisions[0].fields.boost_clock",
            "severity": "optional",
            "details": "unclear revision",
            "source_ids": ["retailer"],
        },
    ]
    capture(rec=rec)
    facts = dataset.export_rows("alice")["facts"]
    disputed = [fact for fact in facts if fact["path"].endswith("boost_clock")]
    assert len(disputed) == 2
    assert all(fact["state"] == fact["value"]["state"] == "conflicted" for fact in disputed)
    assert all(fact["alternatives"] for fact in disputed)
    root = next(fact for fact in disputed if fact["path"] == "fields.boost_clock")
    assert {a["value"] for a in root["alternatives"]} == {5.5, 5.2}
    assert dataset.export_rows("alice")["products"][0]["record_json"] == rec


def test_missing_core_source_and_client_reviews_cannot_verify_facts():
    rec = record()
    rec["fields"]["socket"] = {"value": "AM5"}
    rec["fields"]["threads"] = {"value": 16, "source_ids": ["missing"]}
    capture(
        rec=rec,
        metadata={
            "source_review": [{"source_id": "retailer", "verified": True}],
            "reviews": {"facts_verified": True},
        },
    )
    facts = {fact["path"]: fact for fact in dataset.export_rows("alice")["facts"]}
    assert facts["fields.socket"]["state"] == "unverified"
    assert facts["fields.threads"]["state"] == "unverified"
    assert facts["fields.socket"]["source_status"] == "missing"
    assert facts["fields.threads"]["source_status"] == "unresolved"
    assert facts["fields.cores"]["state"] == "asserted"
    assert all(fact["verification_status"] == "unverified" for fact in facts.values())


def test_replayed_failure_does_not_reopen_completed_photo():
    snapshot = capture()["snapshot_id"]
    failure = {"published": False, "error_code": "temporary"}
    dataset.finish("alice", snapshot, failure, photo={"reason": "timeout"})
    dataset.finish(
        "alice",
        snapshot,
        {"published": True, "revision_id": 30},
        photo={"included": True, "verified": True, "checked_revision_id": 30},
    )
    dataset.finish("alice", snapshot, failure, photo={"reason": "timeout"})
    assert dataset.status("alice")["photo_pending"] == 0
    dataset.finish("alice", snapshot, {"error_code": "different_temporary_failure"})
    assert dataset.status("alice")["photo_pending"] == 0


def test_status_never_builds_fact_or_body_tables(monkeypatch):
    capture()
    monkeypatch.setattr(dataset, "export_rows", lambda *a, **kw: pytest.fail("full export called"))
    assert dataset.status("alice")["products"] == 1


def test_product_query_decodes_only_requested_snapshots(monkeypatch):
    capture(rec=record("selected"))
    for index in range(20):
        capture(rec=record(f"unrelated-{index}"))
    real_loads = dataset.json.loads
    decoded = []

    def track(value, *args, **kwargs):
        result = real_loads(value, *args, **kwargs)
        decoded.append(result)
        return result

    monkeypatch.setattr(dataset.json, "loads", track)
    rows = dataset.export_rows("alice", product_ids=["cpu:amd:selected"])
    assert len(rows["products"]) == 1
    assert not any(
        isinstance(v, dict) and v.get("model", "").startswith("unrelated") for v in decoded
    )
