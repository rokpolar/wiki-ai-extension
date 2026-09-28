"""봇 source/product 상태머신 테스트."""

import time

from app.bot import products
from app.bot.manifest import load_manifest
from app.bot.sources import (
    dequeue_next_source_for_parse,
    get_source,
    mark_source_failed,
    mark_source_parsed,
    mark_source_running,
    sync_manifest_to_redis,
)


def test_sync_source_pages_and_dequeue():
    assert sync_manifest_to_redis(force=True) >= 1
    assert sync_manifest_to_redis() == 0  # manifest가 바뀌지 않았으면 건너뛴다
    source_id = dequeue_next_source_for_parse()
    assert source_id == "danawa-motherboard-p1"
    source = get_source(source_id)
    assert source["template"] == "Motherboard"
    assert source["source_type"] == "danawa_list"
    assert isinstance(source["product_filter"], dict)


def test_source_parse_lifecycle(monkeypatch):
    sync_manifest_to_redis(force=True)
    source_id = dequeue_next_source_for_parse()
    assert mark_source_running(source_id)
    assert not mark_source_running(source_id)
    mark_source_parsed(source_id, products_found=3)
    assert get_source(source_id)["status"] == "parsed"
    assert dequeue_next_source_for_parse() != source_id


def test_source_failure_gives_up_after_max_attempts(monkeypatch):
    monkeypatch.setattr("app.bot.sources.settings.BOT_MAX_ATTEMPTS", 2)
    sync_manifest_to_redis(force=True)
    mark_source_failed("danawa-gpu-p1", code="X", message="x")
    assert get_source("danawa-gpu-p1")["status"] == "failed"
    mark_source_failed("danawa-gpu-p1", code="X", message="x")
    assert get_source("danawa-gpu-p1")["status"] == "skipped"


def _candidate(title="MSI MPG B850I 엣지 TI WIFI", template="Motherboard", source_id="src"):
    return products.upsert_product_candidate(
        source_id=source_id,
        template=template,
        page_title=title,
        source_title=title,
        source_specs_text="AMD B850 M-iTX",
        trusted_domains=["msi.com"],
    )


def test_upsert_and_dequeue_product():
    product = _candidate()
    assert product["trusted_domains"] == ["msi.com"]
    assert products.dequeue_next_product() == product["product_id"]
    assert _candidate()["product_id"] == product["product_id"]  # 같은 제목은 갱신만 한다
    assert len(products.list_products()) == 1


def test_normalize_product_title_strips_distributor():
    assert (
        products.normalize_product_title("ASUS ROG STRIX B850-I  대원씨티에스")
        == "ASUS ROG STRIX B850-I"
    )
    assert products.normalize_product_title("MSI X (중고)") == "MSI X"


def test_failed_product_is_retried_later_then_skipped(monkeypatch):
    monkeypatch.setattr("app.bot.products.settings.BOT_MAX_ATTEMPTS", 2)
    product_id = _candidate()["product_id"]
    assert products.mark_product_running(product_id)
    products.mark_product_failed(product_id, code="LLM_ERROR", message="x")
    assert products.get_product(product_id)["status"] == "failed"
    assert products.dequeue_next_product() is None  # 백오프 시간 전에는 꺼내지 않는다

    products.mark_product_failed(product_id, code="LLM_ERROR", message="x")
    assert products.get_product(product_id)["status"] == "skipped"


def test_drafted_title_blocks_duplicate_candidates():
    product_id = _candidate(source_id="p1")["product_id"]
    products.mark_product_draft_ready(product_id, "draft-1")
    assert _candidate(source_id="p2") is None
    products.requeue_product(product_id)
    assert _candidate(source_id="p2") is not None


def test_recover_stale_running_products(monkeypatch):
    product_id = _candidate()["product_id"]
    products.mark_product_running(product_id)
    later = time.time() + 10_000
    monkeypatch.setattr(products.time, "time", lambda: later)
    assert products.recover_stale_running_products() == 1
    assert products.get_product(product_id)["status"] == "pending"


def test_manifest_has_danawa_sources():
    pages = load_manifest().get("source_pages") or []
    assert {"danawa-motherboard-p1", "danawa-gpu-p1"} <= {p["id"] for p in pages}
