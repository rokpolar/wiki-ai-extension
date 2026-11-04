"""Spec gaps, RAM combinations, unusable HTTP 200 sources, and lost-response recovery."""

import json

import pytest

from app.content.wikitext import fill_empty_infobox_params
from app.products.contract import example_record
from app.products.memory import infobox_fields
from app.products.record import normalize_record
from app.products.spec_gaps import apply_confirmed_specs, diagnose_specs
from app.sources.page_read import assess_usable


def kingston_like():
    record = example_record("ram")
    record["manufacturer"] = "Kingston"
    record["model"] = "FURY Beast DDR5"
    record["sources"][0]["applies_to"]["model"] = record["model"]
    record["fields"] = {
        "memory_type": {"value": "DDR5", "source_ids": ["s1"]},
        "form_factor": {"value": "DIMM", "source_ids": ["s1"]},
        "overclock_profiles": {"items": ["Intel XMP 3.0"], "source_ids": ["s1"]},
    }
    record["skus"] = []
    return record


def test_current_ram_gaps_are_not_the_stored_required_field_snapshot():
    result = normalize_record(kingston_like())
    assert result["ok"], result["errors"]
    assert result["missing_fields"] == [
        "용량",
        "동작 클럭",
        "램 타이밍",
        "동작 전압",
        "방열판",
        "출시일",
        "출시가격",
        "SKU 사양",
    ]
    reasons = {item["param"]: item["reason"] for item in result["spec_diagnosis"]["fields"]}
    assert reasons["용량"] == "source_unobtained"
    assert result["spec_diagnosis"]["blocks_publication"] is False
    assert not any(item["code"] == "missing_required_field" for item in result["errors"])
    stored = {"missing_fields": [], "note": "과거 필수 칸 스냅샷"}
    assert stored["missing_fields"] != result["missing_fields"]


def test_gap_reasons_and_value_states_stay_distinct():
    record = kingston_like()
    record["sources"][0]["read_status"] = "failed"
    failed = diagnose_specs(record, {})
    assert {item["reason"] for item in failed["fields"] if item["gap"]} == {"extraction_failed"}
    record = kingston_like()
    mapped = diagnose_specs(
        record,
        {},
        [{"param": "용량", "value": "32 GB", "source_id": "s1"}],
    )
    assert (
        next(item for item in mapped["fields"] if item["param"] == "용량")["reason"]
        == "mapping_missing"
    )
    record["fields"]["heatsink"] = {"state": "unknown", "source_ids": ["s1"]}
    record["fields"]["voltage"] = {"state": "not_applicable", "source_ids": ["s1"]}
    record["fields"]["module_count"] = {"value": 0, "source_ids": ["s1"]}
    result = normalize_record(record)
    states = {item["param"]: item for item in result["spec_diagnosis"]["fields"]}
    assert states["방열판"]["reason"] == "unknown" and states["방열판"]["gap"] is False
    assert "방열판" not in result["missing_fields"]
    assert states["동작 전압"]["reason"] == "not_applicable"
    assert result["infobox_fields"]["동작 전압"] == "해당 없음"
    record["fields"]["heatsink"] = {"value": False, "source_ids": ["s1"]}
    record["fields"]["capacity"] = {"value": 0, "unit": "GB", "source_ids": ["s1"]}
    rendered = normalize_record(record)
    assert rendered["infobox_fields"]["방열판"] == "아니요"
    assert rendered["infobox_fields"]["용량"] == "0 GB"
    assert "용량" not in rendered["missing_fields"] and "방열판" not in rendered["missing_fields"]


def test_confirmed_specs_fill_only_gaps_and_keep_the_article_body():
    record = kingston_like()
    observations = [
        {"param": "용량", "value": "32 GB", "source_id": "s1"},
        {"param": "동작 클럭", "value": "6000 MT/s", "source_id": "s1"},
    ]
    updated, report = apply_confirmed_specs(
        record,
        [
            {"param": "용량", "value": {"value": 32, "unit": "GB", "source_ids": ["s1"]}},
            {"param": "동작 클럭", "value": {"value": 9999, "unit": "MT/s", "source_ids": ["s1"]}},
            {"param": "방열판", "value": {"state": "unknown"}},
        ],
        observations,
    )
    assert report["applied"] == ["용량"]
    assert {item["code"] for item in report["rejected"]} == {
        "observation_conflict",
        "missing_source",
    }
    assert updated["fields"]["memory_type"]["value"] == "DDR5"
    text = "== 개요 ==\n기존 문장을 유지한다.\n{{DRAM|이름=Kingston FURY Beast DDR5|메모리 규격=DDR5}}\n"
    filled, changed = fill_empty_infobox_params(
        text, "DRAM", {"용량": "32 GB", "메모리 규격": "DDR4"}
    )
    assert changed == ["용량"]
    assert "기존 문장을 유지한다." in filled and "DDR5" in filled and "DDR4" not in filled
    normalized = normalize_record(updated)
    assert normalized["infobox_fields"]["용량"] == "32 GB"
    assert "용량" not in normalized["missing_fields"]
    assert "동작 클럭" in normalized["missing_fields"]


def test_ram_search_values_do_not_invent_cross_products_or_merge_revisions():
    record = example_record("ram")
    record["fields"] = {
        "capacity_gb": {"items": [32, 64], "source_ids": ["s1"]},
        "speed_mts": {"items": [6000, 5600], "source_ids": ["s1"]},
        "capacity_per_module": {"value": 16, "unit": "GB", "source_ids": ["s1"]},
        "module_count": {"value": 2, "source_ids": ["s1"]},
        "overclock_profiles": {"items": ["EXPO"], "source_ids": ["s1"]},
    }
    record["skus"] = [
        {
            "sku": "A",
            "hardware_revision": "V1",
            "capacity_gb": 32,
            "speed_mts": [6000],
            "timings": "CL30",
            "voltage_v": 1.35,
            "source_ids": ["s1"],
        },
        {
            "sku": "B",
            "hardware_revision": "V2",
            "capacity_gb": 64,
            "speed_mts": [5600],
            "timings": "CL40",
            "voltage_v": 1.25,
            "source_ids": ["s1"],
        },
    ]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    rows = json.loads(result["infobox_fields"]["SKU 사양"])
    assert rows[0]["hardware_revision"] == "V1" and rows[0]["speed_mts"] == [6000]
    assert not any(row["capacity_gb"] == 64 and 6000 in row["speed_mts"] for row in rows)
    assert "EXPO" not in result["infobox_fields"]["SKU 사양"]
    assert "16 GB" not in result["infobox_fields"]["용량"]
    bare = example_record("ram")
    bare["hardware_revision"] = None
    bare["fields"] = {"memory_type": {"value": "DDR5", "source_ids": ["s1"]}}
    bare["skus"] = []
    bare["revisions"] = [
        {
            "name": "V1",
            "hardware_revision": "V1",
            "fields": {
                "capacity": {"value": 32, "unit": "GB", "source_ids": ["s1"]},
                "speed": {"value": 6000, "unit": "MT/s", "source_ids": ["s1"]},
            },
        },
        {
            "name": "V2",
            "hardware_revision": "V2",
            "fields": {
                "capacity": {"value": 64, "unit": "GB", "source_ids": ["s1"]},
                "speed": {"value": 5600, "unit": "MT/s", "source_ids": ["s1"]},
            },
        },
    ]
    family = normalize_record(bare)
    assert family["ok"], family["errors"]
    assert "SKU 사양" not in family["infobox_fields"]
    assert "용량" not in family["infobox_fields"]
    assert family["revision_sections"][0]["infobox_fields"]["용량"] == "32 GB"
    assert family["revision_sections"][1]["infobox_fields"]["동작 클럭"] == "5600 MT/s"
    assert "6000" not in family["revision_sections"][1]["infobox_fields"]["동작 클럭"]
    assert infobox_fields({"fields": bare["fields"], "skus": []}) == {}


def test_empty_or_blocked_http_200_is_not_a_usable_source():
    assert assess_usable({"text": "", "tables": []}) == (False, "empty_body")
    assert assess_usable({"text": "Just a moment...", "tables": []}) == (False, "blocked_page")
    assert assess_usable({"text": "용량 32 GB", "tables": []})[0] is True


def _lose_checkpoint(monkeypatch, action_name):
    from app.plugin import store

    original = store.request_checkpoint
    seen = {"count": 0}

    def lose(owner, action, key, fingerprint, response=None):
        if action == action_name and response is not None and seen["count"] == 0:
            seen["count"] += 1
            raise RuntimeError(action_name + " response lost")
        return original(owner, action, key, fingerprint, response)

    monkeypatch.setattr(store, "request_checkpoint", lose)
    return original


def test_lost_record_response_reuses_the_saved_record(monkeypatch):
    from app.plugin import store
    from tests.test_product_pipeline import configure, prepare, submit

    configure(monkeypatch)
    prepared = prepare()
    original = _lose_checkpoint(monkeypatch, "submit_record")
    with pytest.raises(RuntimeError, match="submit_record response lost"):
        submit(prepared)
    assert store.get_product_record(prepared["product"]["product_id"], "alice")
    monkeypatch.setattr(store, "request_checkpoint", original)
    result = submit(prepared)
    assert result["outcome"] == "draft_reported"
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM product_records").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM drafts").fetchone()[0] == 1


def test_lost_draft_response_reuses_the_saved_draft(monkeypatch):
    from app.plugin import store
    from tests.test_product_pipeline import configure, prepare, submit

    configure(monkeypatch)
    prepared = prepare()
    original = _lose_checkpoint(monkeypatch, "submit_draft")
    with pytest.raises(RuntimeError, match="submit_draft response lost"):
        submit(prepared)
    monkeypatch.setattr(store, "request_checkpoint", original)
    result = submit(prepared)
    assert result["outcome"] == "draft_reported"
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM drafts").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM product_records").fetchone()[0] == 1


def test_lost_wiki_response_reuses_the_confirmed_revision(monkeypatch):
    from app.plugin import store
    from tests.test_product_pipeline import configure, prepare, submit

    wiki = configure(monkeypatch)
    prepared = prepare()
    published = submit(prepared, "publish")
    assert published["published"] and published["published_revision_id"] > 0
    with store.connect() as conn:
        conn.execute("UPDATE product_submissions SET result_json=NULL")
        conn.execute("UPDATE work_items SET state='validated',lease_expires_at=0")
    again = submit(prepared, "publish")
    assert again["published"] and again["draft_id"] == published["draft_id"]
    assert again["published_revision_id"] == published["published_revision_id"]
    assert len(wiki.saved) == 1


def test_http_200_block_page_is_reported_as_unusable_not_success(monkeypatch):
    from app.integrations.http import FetchResult
    from app.plugin import sources
    from app.sources import product

    html = "<html><body><h1>Just a moment...</h1></body></html>"

    def blocked(url):
        return FetchResult(url, 200, {"content-type": "text/html"}, html.encode())

    monkeypatch.setattr(sources, "fetch", blocked)
    monkeypatch.setattr(product, "fetch", blocked)
    page = sources.fetch_page_text("https://example.com/p")
    assert page["success"] is False and page["usable"] is False
    assert page["error_code"] == "blocked_page" and page["stage"] == "read_body"
    assert page["retryable"] is False and page["next_action"]
    item = product.fetch_product_source("https://example.com/p")
    assert item["success"] is False and item["extraction_status"] == "unusable"
    assert item["error_code"] == "blocked_page"


def test_remote_failures_carry_a_stage_and_next_action():
    from app.sources.errors import http_failure

    limited = http_failure("https://example.com", 429)
    assert limited["retryable"] is True and limited["stage"] == "fetch"
    assert limited["error_code"] == "rate_limited" and limited["next_action"]
    gone = http_failure("https://example.com", 404)
    assert gone["retryable"] is False and gone["checkpoint"] is None


def test_unconfirmed_wiki_save_does_not_mark_the_draft_failed(monkeypatch):
    """An uncertain save may have reached the wiki, so only a definite failure is 'failed'."""
    from app.plugin import publication_store, store
    from tests.test_draft_publication import PRINCIPAL, approved, prepared

    _wiki, draft = prepared(monkeypatch)
    attempt, _ = publication_store.claim(draft, PRINCIPAL, approved(draft))
    publication_store.fail(attempt, "network_timeout", True)
    assert store.get_draft(draft["draft_id"], "alice")["status"] == "publishing"
    publication_store.fail(attempt, "permission_denied", False)
    assert store.get_draft(draft["draft_id"], "alice")["status"] == "failed"


def test_revalidation_reports_no_specification_update_and_keeps_the_stored_snapshot(monkeypatch):
    from app.plugin import draft_management, store
    from tests.test_draft_publication import PRINCIPAL, prepared

    _, draft = prepared(monkeypatch)
    with store.connect() as conn:
        conn.execute(
            "UPDATE drafts SET policy_version='old' WHERE draft_id=?", (draft["draft_id"],)
        )
    monkeypatch.setattr(
        draft_management, "get_template_data", lambda _: {"params": {"이름": {}, "사진": {}}}
    )
    child = draft_management.revalidate(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "spec-key"
    )
    retry = draft_management.revalidate(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "spec-key"
    )
    for response in (child, retry):
        assert response["specification_updated"] is False and "사양" in response["note"]
    detail = draft_management.detail(PRINCIPAL, child["draft_id"], {})
    snapshot = detail["validation_snapshot"]
    assert snapshot["missing_fields"] == child["validation"]["missing_fields"]
    assert "현재 사양 진단이 아니다" in snapshot["note"]


def test_save_record_rejects_unsourced_or_non_gap_confirmed_specs():
    from app.plugin import saving

    record = kingston_like()
    result = saving.save_record(
        "alice",
        {},
        record,
        confirmed_specs=[
            {"param": "용량", "value": {"value": 32, "unit": "GB"}},
            {"param": "메모리 규격", "value": {"value": "DDR4", "source_ids": ["s1"]}},
        ],
    )
    assert result["saved"] is False and result["error_code"] == "unconfirmed_spec"
    assert {item["code"] for item in result["rejected"]} == {"missing_source", "not_a_current_gap"}
    assert result["spec_diagnosis"]["blocks_publication"] is False
