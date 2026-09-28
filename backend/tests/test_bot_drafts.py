"""봇 초안 저장소·검토 흐름 테스트."""

from app.bot import products, review
from app.bot.drafts import (
    bot_draft_stats,
    compute_field_coverage,
    get_bot_draft,
    list_bot_drafts,
    save_bot_draft,
)


def _draft(title="테스트 GPU", product_id="src:gpu", templatedata=None, fields=None):
    return save_bot_draft(
        product_id=product_id,
        source_id="src",
        page_title=title,
        template_name="GPU",
        fields=fields or {"제조사": "MSI"},
        body_wikitext="",
        source_url="https://example.com/gpu",
        source_text="spec text",
        templatedata=templatedata,
    )


def test_save_and_list_bot_draft():
    draft = _draft(
        templatedata={"params": {"제조사": {"required": True}, "TDP": {"suggested": True}}},
    )
    assert get_bot_draft(draft["draft_id"])["page_title"] == "테스트 GPU"
    items = list_bot_drafts(status="pending_review")
    assert [item["draft_id"] for item in items] == [draft["draft_id"]]
    assert items[0]["coverage_pct"] == 50.0
    assert bot_draft_stats()["pending_review"] == 1


def test_compute_field_coverage():
    assert compute_field_coverage({"a": "1"}, None)["coverage_pct"] == 100.0
    templatedata = {"params": {"a": {"required": True, "aliases": ["A"]}, "b": {"required": True}}}
    coverage = compute_field_coverage({"A": "x"}, templatedata)
    assert coverage["required_filled"] == 1
    assert coverage["coverage_pct"] == 50.0


def test_reject_all_pending():
    first, second = _draft("A", "src:a"), _draft("B", "src:b")
    assert review.reject_all_pending(reason="전체 삭제") == 2
    assert get_bot_draft(first["draft_id"])["status"] == "rejected"
    assert get_bot_draft(second["draft_id"])["reject_reason"] == "전체 삭제"
    assert list_bot_drafts(status="pending_review") == []


def _ready_product(title: str) -> tuple[dict, dict]:
    product = products.upsert_product_candidate(
        source_id="danawa-gpu-p1",
        template="GPU",
        page_title=title,
        source_title=title,
        source_specs_text="x",
    )
    draft = _draft(title, product["product_id"])
    products.mark_product_draft_ready(product["product_id"], draft["draft_id"])
    return product, draft


def test_reject_requeues_product():
    product, draft = _ready_product("MSI RTX 5070")
    review.reject_draft(draft["draft_id"], "테스트 거절")
    reloaded = products.get_product(product["product_id"])
    assert reloaded["status"] == "pending"
    assert reloaded["draft_id"] == ""


def test_requeue_products_for_rejected_drafts():
    product, draft = _ready_product("ASUS RTX 5080")
    review.reject_draft(draft["draft_id"], "전체 삭제")
    # 거절 후에도 draft_ready로 남아 있던 기존 데이터를 흉내 낸다
    products.set_product_status(product["product_id"], "draft_ready", draft_id=draft["draft_id"])
    assert review.requeue_products_for_rejected_drafts() == 1
    assert products.get_product(product["product_id"])["status"] == "pending"


def test_recollect_rejects_draft_and_requeues():
    product, draft = _ready_product("ASUS RTX 5090")
    assert review.recollect(get_bot_draft(draft["draft_id"]))
    assert get_bot_draft(draft["draft_id"])["reject_reason"] == "재수집 요청"
    assert products.get_product(product["product_id"])["status"] == "pending"


def test_publish_draft_builds_wikitext_and_marks_published(monkeypatch):
    _, draft = _ready_product("MSI RTX 5060")
    captured = {}

    def fake_publish(title, wikitext, **kwargs):
        captured.update(title=title, wikitext=wikitext, **kwargs)
        return {"page_title": title, "url": "https://wiki.test/x", "saved": True}

    monkeypatch.setattr(review, "publish_new_page", fake_publish)
    monkeypatch.setattr(review, "get_template_data", lambda name: {"params": {"사진": {}}})
    monkeypatch.setattr(review, "upload_representative_image", lambda image, **kw: "board.jpg")

    review.publish_draft(
        get_bot_draft(draft["draft_id"]),
        wiki_cookies={"s": "1"},
        wiki_username="Admin",
        representative_image={"base64": "", "mime": "image/jpeg"},
    )
    assert "{{GPU" in captured["wikitext"]
    assert "board.jpg" in captured["wikitext"]
    assert captured["wiki_username"] == "Admin"
    assert get_bot_draft(draft["draft_id"])["status"] == "published"
