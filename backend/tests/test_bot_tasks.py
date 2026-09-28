"""부품 수집 봇 Celery 작업 흐름 테스트."""

from unittest.mock import MagicMock

import pytest

from app.bot import products, sources, tasks
from app.bot.circuit import set_bulk_mode
from app.bot.drafts import get_bot_draft


@pytest.fixture
def product_id():
    return products.upsert_product_candidate(
        source_id="danawa-gpu-p1",
        template="GPU",
        page_title="MSI 지포스 RTX 5070 게이밍 트리오 OC D7 12GB",
        source_title="MSI 지포스 RTX 5070 게이밍 트리오 OC D7 12GB",
        source_specs_text="RTX 5070 / 12GB GDDR7 / 부스트클럭 2610MHz / PCIe5.0",
    )["product_id"]


@pytest.fixture
def ingest_deps(monkeypatch):
    monkeypatch.setattr(tasks, "enrich_product_specs", lambda **kw: (kw["base_specs_text"], []))
    monkeypatch.setattr(
        tasks,
        "get_template_data",
        lambda name: {"params": {"chipset": {"required": True}, "memory_size": {"required": True}}},
    )
    monkeypatch.setattr(
        tasks,
        "extract_template_fields",
        lambda **kw: {
            "fields": {"chipset": "RTX 5070", "memory_size": "12GB", "hallucinated": "x"},
            "body_wikitext": "",
        },
    )


def test_ingest_creates_draft(product_id, ingest_deps):
    products.mark_product_running(product_id)
    result = tasks.ingest_product_draft_task.apply(kwargs={"product_id": product_id}).get()
    assert result["status"] == "success"
    draft = get_bot_draft(result["draft_id"])
    assert draft["fields"] == {"chipset": "RTX 5070", "memory_size": "12GB"}
    assert products.get_product(product_id)["status"] == "draft_ready"


def test_ingest_defers_when_budget_exhausted(product_id, monkeypatch):
    monkeypatch.setattr(tasks, "bot_ingest_budget_remaining", lambda: 0)
    result = tasks.ingest_product_draft_task.apply(kwargs={"product_id": product_id}).get()
    assert result == {"status": "deferred", "code": "DAILY_LIMIT"}
    assert products.get_product(product_id)["status"] == "deferred"


def test_ingest_llm_failure_records_circuit(product_id, ingest_deps, monkeypatch):
    def fail(**kw):
        raise ValueError("bad json")

    recorded = MagicMock()
    monkeypatch.setattr(tasks, "extract_template_fields", fail)
    monkeypatch.setattr(tasks, "record_llm_failure", recorded)
    result = tasks.ingest_product_draft_task.apply(kwargs={"product_id": product_id}).get()
    assert result == {"status": "failed", "code": "LLM_ERROR"}
    recorded.assert_called_once()
    assert products.get_product(product_id)["status"] == "failed"


def test_parse_source_registers_candidates(monkeypatch):
    sources.sync_manifest_to_redis(force=True)
    monkeypatch.setattr(tasks, "fetch_url_content", lambda url: {"url": url, "text": "listing"})
    monkeypatch.setattr(
        tasks,
        "parse_danawa_search_text",
        lambda text, product_filter: [
            {
                "page_title": "ASUS ROG STRIX B850-I GAMING WIFI",
                "source_title": "ASUS ROG STRIX B850-I GAMING WIFI",
                "source_specs_text": "AMD(소켓AM5) / AMD B850 / DDR5 / M-iTX / M.2 2개 / 무선랜",
            }
        ],
    )
    result = tasks.parse_danawa_source_task.apply(
        kwargs={"source_id": "danawa-motherboard-p1"}
    ).get()
    assert result == {"status": "success", "products_found": 1}
    assert sources.get_source("danawa-motherboard-p1")["status"] == "parsed"
    assert products.product_queue_stats()["total_products"] == 1


def test_tick_enqueues_source_first_then_products(product_id, monkeypatch):
    parse_async = MagicMock()
    ingest_async = MagicMock()
    monkeypatch.setattr(tasks.parse_danawa_source_task, "apply_async", parse_async)
    monkeypatch.setattr(tasks.ingest_product_draft_task, "apply_async", ingest_async)

    first = tasks.tick_bot_ingest.apply().get()
    assert first["status"] == "enqueued_source"
    parse_async.assert_called_once()

    monkeypatch.setattr(tasks.sources, "dequeue_next_source_for_parse", lambda: None)
    set_bulk_mode(True)
    second = tasks.tick_bot_ingest.apply().get()
    assert second == {"status": "enqueued_product", "product_ids": [product_id], "bulk_mode": True}
    assert ingest_async.call_args.kwargs["queue"] == "bot_ingest"


def test_tick_stops_when_circuit_open(monkeypatch):
    monkeypatch.setattr(tasks, "is_llm_circuit_open", lambda: True)
    assert tasks.tick_bot_ingest.apply().get()["status"] == "circuit_open"
