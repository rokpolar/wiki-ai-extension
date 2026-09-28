"""봇 draft 저장소 테스트."""

from unittest.mock import patch

import fakeredis

from app.bot.drafts import (
    compute_field_coverage,
    get_bot_draft,
    list_bot_drafts,
    reject_all_pending_bot_drafts,
    reject_bot_draft,
    save_bot_draft,
)


@patch("app.bot.drafts._redis")
def test_save_and_list_bot_draft(mock_redis_fn):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_redis_fn.return_value = client

    draft = save_bot_draft(
        product_id="danawa-motherboard:msi-b850m",
        source_id="danawa-motherboard",
        page_title="테스트 CPU",
        template_name="CPU",
        fields={"제조사": "Intel"},
        body_wikitext="== 개요 ==\n테스트",
        source_url="https://example.com/cpu",
        source_text="spec text",
        templatedata={
            "params": {
                "제조사": {"required": True},
                "TDP": {"suggested": True},
            }
        },
    )
    loaded = get_bot_draft(draft["draft_id"])
    assert loaded["page_title"] == "테스트 CPU"
    items = list_bot_drafts(status="pending_review")
    assert len(items) == 1
    assert items[0]["coverage_pct"] > 0


def test_compute_field_coverage_without_templatedata():
    coverage = compute_field_coverage({"a": "1"}, None)
    assert coverage["coverage_pct"] == 100.0


@patch("app.bot.drafts._redis")
def test_reject_all_pending_bot_drafts(mock_redis_fn):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_redis_fn.return_value = client

    draft_a = save_bot_draft(
        product_id="src:a",
        source_id="src",
        page_title="초안 A",
        template_name="GPU",
        fields={"제조사": "MSI"},
        body_wikitext="",
        source_url="https://example.com/a",
        source_text="",
        templatedata=None,
    )
    draft_b = save_bot_draft(
        product_id="src:b",
        source_id="src",
        page_title="초안 B",
        template_name="GPU",
        fields={"제조사": "ASUS"},
        body_wikitext="",
        source_url="https://example.com/b",
        source_text="",
        templatedata=None,
    )

    rejected = reject_all_pending_bot_drafts(reason="전체 삭제")
    assert rejected == 2
    assert get_bot_draft(draft_a["draft_id"])["status"] == "rejected"
    assert get_bot_draft(draft_b["draft_id"])["status"] == "rejected"
    assert list_bot_drafts(status="pending_review") == []


@patch("app.bot.products._redis")
@patch("app.bot.drafts._redis")
def test_reject_bot_draft_requeues_product(mock_drafts_redis, mock_products_redis):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_drafts_redis.return_value = client
    mock_products_redis.return_value = client

    from app.bot.products import (
        get_product_by_id,
        mark_product_draft_ready,
        upsert_product_candidate,
    )

    product = upsert_product_candidate(
        source_id="danawa-gpu-p1",
        template="GPU",
        page_title="MSI RTX 5070",
        source_title="MSI RTX 5070",
        source_specs_text="RTX 5070",
    )
    draft = save_bot_draft(
        product_id=product["product_id"],
        source_id="danawa-gpu-p1",
        page_title="MSI RTX 5070",
        template_name="GPU",
        fields={"제조사": "MSI"},
        body_wikitext="",
        source_url="https://example.com/gpu",
        source_text="",
        templatedata=None,
    )
    mark_product_draft_ready(product["product_id"], draft["draft_id"])

    reject_bot_draft(draft["draft_id"], "테스트 거절")

    reloaded = get_product_by_id(product["product_id"])
    assert reloaded["status"] == "pending"
    assert reloaded["draft_id"] == ""


@patch("app.bot.products._redis")
@patch("app.bot.drafts._redis")
def test_requeue_products_for_rejected_drafts(mock_drafts_redis, mock_products_redis):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_drafts_redis.return_value = client
    mock_products_redis.return_value = client

    from app.bot.drafts import reject_bot_draft, requeue_products_for_rejected_drafts
    from app.bot.products import (
        get_product_by_id,
        mark_product_draft_ready,
        set_product_status,
        upsert_product_candidate,
    )

    product = upsert_product_candidate(
        source_id="danawa-gpu-p1",
        template="GPU",
        page_title="ASUS RTX 5080",
        source_title="ASUS RTX 5080",
        source_specs_text="RTX 5080",
    )
    draft = save_bot_draft(
        product_id=product["product_id"],
        source_id="danawa-gpu-p1",
        page_title="ASUS RTX 5080",
        template_name="GPU",
        fields={"제조사": "ASUS"},
        body_wikitext="",
        source_url="https://example.com/gpu",
        source_text="",
        templatedata=None,
    )
    mark_product_draft_ready(product["product_id"], draft["draft_id"])
    reject_bot_draft(draft["draft_id"], "전체 삭제")
    # 거절 후에도 draft_ready로 남아 있는 기존 데이터를 시뮬레이션한다.
    set_product_status(
        product["source_id"],
        product["product_key"],
        "draft_ready",
        draft_id=draft["draft_id"],
    )

    requeued = requeue_products_for_rejected_drafts()
    assert requeued == 1
    assert get_product_by_id(product["product_id"])["status"] == "pending"
