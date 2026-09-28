"""bot source/product 상태머신 테스트."""

from unittest.mock import patch

import fakeredis

from app.bot.manifest import load_manifest
from app.bot.products import dequeue_next_product, get_product_by_id, upsert_product_candidate
from app.bot.sources import dequeue_next_source_for_parse, get_source, sync_manifest_to_redis


@patch("app.bot.sources._redis")
def test_sync_source_pages(mock_redis_fn):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_redis_fn.return_value = client
    added = sync_manifest_to_redis(force=True)
    assert added >= 1
    source_id = dequeue_next_source_for_parse()
    assert source_id == "danawa-motherboard-p1"
    source = get_source(source_id)
    assert source["template"] == "Motherboard"
    assert source["source_type"] == "danawa_list"


@patch("app.bot.products._redis")
def test_upsert_and_dequeue_product(mock_redis_fn):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_redis_fn.return_value = client
    product = upsert_product_candidate(
        source_id="danawa-motherboard",
        template="Motherboard",
        page_title="MSI MPG B850I 엣지 TI WIFI",
        source_title="MSI MPG B850I 엣지 TI WIFI",
        source_specs_text="AMD B850 M-iTX",
        source_url="https://search.danawa.com/...",
        trusted_domains=["asus.com"],
    )
    product_id = product["product_id"]
    assert dequeue_next_product() == product_id
    loaded = get_product_by_id(product_id)
    assert loaded["page_title"] == "MSI MPG B850I 엣지 TI WIFI"


def test_manifest_has_danawa_source():
    manifest = load_manifest()
    pages = manifest.get("source_pages") or []
    assert any(p["id"] == "danawa-motherboard-p1" for p in pages)
    assert any(p["id"] == "danawa-gpu-p1" for p in pages)
