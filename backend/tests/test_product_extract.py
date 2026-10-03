"""제품명 대조, 다나와 추출, 배치 실패 격리."""

from pathlib import Path

import pytest

from app.products.batch import bulk_extract_products
from app.products.match import match_products
from app.products.normalize import name_similarity
from app.products.template_map import map_product_to_template
from app.sources.errors import http_failure
from app.sources.product import extract_danawa

FIXTURE = Path(__file__).parent / "fixtures" / "danawa" / "rtx4080super.html"
LONG_NAME = "ZOTAC GAMING 지포스 RTX 4080 SUPER Trinity D6X 16GB Black"
MID_NAME = "ZOTAC GAMING GeForce RTX 4080 SUPER Trinity Black"
SHORT_NAME = "RTX 4080 SUPER Trinity Black"
SKU = "ZT-D40820D-10P"


def test_product_name_variants_have_high_similarity():
    assert name_similarity(LONG_NAME, MID_NAME) == 1.0
    assert name_similarity(LONG_NAME, SHORT_NAME) == 1.0
    assert name_similarity(MID_NAME, SHORT_NAME) == 1.0


def test_sku_finds_existing_page_without_editing_it():
    page = {
        "page_title": "ZOTAC GAMING 지포스 RTX 4080 SUPER Trinity D6X 16GB Black",
        "wikitext": "{{GPU\n|이름=ZOTAC GAMING 지포스 RTX 4080 SUPER Trinity D6X 16GB Black\n|제조사=ZOTAC\n|모델번호=ZT-D40820D-10P\n}}",
    }
    found = match_products([page], product_name="", manufacturer="ZOTAC", model_number=SKU)
    assert found["exact_match"]["page_title"] == page["page_title"]
    assert found["exact_match"]["confidence"] >= 0.9
    assert "model_number" in found["exact_match"]["matched_by"]
    assert page["wikitext"].startswith("{{GPU")


def test_danawa_fixture_extracts_labeled_specs_only():
    product = extract_danawa(
        FIXTURE.read_text(encoding="utf-8"), "https://prod.danawa.com/info/?pcode=33992774"
    )
    assert product["success"] is True
    assert product["site"] == "danawa"
    assert product["product_name"] == LONG_NAME
    assert product["manufacturer"] == "ZOTAC"
    assert product["model_number"] == SKU
    assert product["category"] == "GPU"
    assert "RTX 4080 SUPER" in product["specs"]["chipset"]
    assert product["specs"]["interface"] == "PCIe 4.0 x16"
    assert product["specs"]["length"] == "306.8mm"
    assert product["specs"]["boost_clock"] == "2550MHz"
    assert product["specs"]["cores"] == "10240개"
    assert product["specs"]["memory"] == "GDDR6X"
    assert product["specs"]["power"] == "320W"
    assert product["specs"]["recommended_psu"] == "750W"
    assert "고객센터" not in product["clean_text"]
    assert "raw_text" not in product
    assert product["images"] == ["https://img.danawa.com/prod_img/example.jpg"]

    mapped = map_product_to_template(product, "GPU")
    assert mapped["fields"]["제조사"] == "ZOTAC"
    assert mapped["fields"]["권장 파워"] == "750W"
    assert mapped["fields"]["TDP"] == "320W"
    assert "사진" not in mapped["fields"]
    assert "출시일" in mapped["missing_fields"]
    assert any(fact["value"] == SKU for fact in mapped["facts"])


def test_remote_block_is_structured():
    failure = http_failure("https://example.test/a", 468)
    assert failure["success"] is False
    assert failure["error_type"] == "remote_block"
    assert failure["retryable"] is False
    assert failure["status"] == 468


def test_batch_keeps_going_when_one_item_fails():
    def fetch_one(url: str) -> dict:
        if url.endswith("bad"):
            return http_failure(url, 468)
        return {
            "success": True,
            "source_url": url,
            "product_name": url,
            "manufacturer": None,
            "model_number": None,
            "specs": {},
            "images": [],
            "warnings": [],
        }

    items = [{"url": f"https://example.test/{index}"} for index in range(9)]
    items.append({"url": "https://example.test/bad"})
    result = bulk_extract_products(items, fetch_one=fetch_one)
    assert result["processed"] == 10
    assert len(result["success"]) == 9
    assert result["failed"][0]["error_type"] == "remote_block"
    assert "468" in result["failed"][0]["message"]


def test_batch_rejects_more_than_the_limit():
    items = [{"url": f"https://example.test/{index}"} for index in range(21)]
    with pytest.raises(ValueError, match="20"):
        bulk_extract_products(items, fetch_one=lambda url: {"success": True})
