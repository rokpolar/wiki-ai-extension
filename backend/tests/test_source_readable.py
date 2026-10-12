import pytest

from app.integrations.http import FetchError, FetchResult
from app.plugin import sources
from app.sources import product
from app.sources.readable import extract_readable

HTML = """<html><head><title>AXP90-X53</title><link rel="canonical" href="/product/x53" /></head><body><nav>MENU MENU</nav><main><h1>AXP90-X53</h1><table><tr><th>Heatsink height</th><td>38 mm</td><td>without fan</td></tr><tr><th>Fan thickness</th><td>15 mm</td></tr></table><a href="../manual/x53.pdf">Installation manual</a></main><footer>Footer</footer></body></html>"""


def test_tables_conditions_and_manual_links_are_preserved():
    out = extract_readable(HTML, "https://maker.example/product/x53")
    assert "MENU" not in out["text"] and "Footer" not in out["text"]
    assert out["tables"][0]["rows"][0] == ["Heatsink height", "38 mm", "without fan"]
    assert out["downloads"][0]["url"] == "https://maker.example/manual/x53.pdf"
    assert out["canonical_url"] == "https://maker.example/product/x53"


def test_malformed_html_link_does_not_discard_product_text():
    html = '<link rel="canonical" href="http://[invalid"><main>53 mm<a href="http://[invalid">manual</a><a href="/manual.pdf">manual</a></main>'
    out = extract_readable(html, "https://maker.example/product")
    assert "53 mm" in out["text"]
    assert out["canonical_url"] is None
    assert out["downloads"][0]["url"] == "https://maker.example/manual.pdf"
    assert out["link_errors"]


@pytest.mark.parametrize("status,kind", [(403, "remote_block"), (429, "rate_limited")])
@pytest.mark.parametrize(
    "module,fn", [(sources, sources.fetch_page_text), (product, product.fetch_product_source)]
)
def test_remote_failure_is_not_success(monkeypatch, status, kind, module, fn):
    monkeypatch.setattr(
        module, "fetch", lambda url: FetchResult(url, status, {"retry-after": "30"})
    )
    out = fn("[product](https://maker.example/product)")
    assert not out["success"] and out["error_type"] == kind
    assert out["requested_url"] == "https://maker.example/product"
    assert out["retry_after"] == "30" and out["checked_at"]


def test_other_read_channel_does_not_turn_fetch_failure_into_success(monkeypatch):
    def failing(url):
        raise FetchError("FETCH_TIMEOUT", "timeout")

    monkeypatch.setattr(sources, "fetch", failing)
    assert sources.fetch_page_text("https://maker.example/product")["error_type"] == "timeout"
    assert not sources.fetch_page_text("bad [link](https://maker.example/product)")["success"]


def test_product_keeps_unmapped_table_rows_and_urls(monkeypatch):
    monkeypatch.setattr(product, "fetch", lambda url: FetchResult(url, 200, {}, HTML.encode()))
    out = product.fetch_product_source("https://maker.example/product/x53")
    assert out["success"] and out["extra_specs"]["Heatsink height"] == "38 mm"
    assert out["tables"][0]["rows"][0][2] == "without fan"
    assert out["downloads"] and out["claim_verification"] == "unverified"


def test_json_ld_product_is_extracted_but_ambiguous_list_is_not_selected():
    html = '<script type="application/ld+json">{"@type":"Product","name":"AXP90-X53","brand":{"name":"Thermalright"},"mpn":"AXP90-X53","sku":"X53-B"}</script>'
    out = product.extract_generic(html, "https://maker.example/x53")
    assert out["product_name"] == "AXP90-X53" and out["model_number"] == "AXP90-X53"
    assert out["sku"] == "X53-B"
    many = '<script type="application/ld+json">[{"@type":"Product","name":"A"},{"@type":"Product","name":"B"}]</script>'
    out = product.extract_generic(many, "https://maker.example/catalog")
    assert out["product_name"] is None and out["warnings"]
