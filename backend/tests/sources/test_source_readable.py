import pytest

from app.integrations.http import FetchError, FetchResult
from app.sources import pages as sources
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


def test_total_table_budget_and_cell_truncation():
    import json

    from app.sources.readable import OUTPUT_MAX_BYTES, extract_readable

    result = extract_readable(
        "<main><table><tr><td>" + "가" * 300000 + "</td></tr></table></main>",
        "https://example.test/a",
        1000,
    )
    assert len(json.dumps(result, ensure_ascii=False).encode()) <= OUTPUT_MAX_BYTES
    assert result["tables_truncated"]
    assert len(result["tables"][0]["rows"][0][0]) <= 1024
    assert result["truncations"]


def test_nested_tables_are_not_duplicated_in_parent_cells_or_body():
    out = extract_readable(
        "<main>Body<table><tr><td>Outer</td><td>Before<table><tr><td>NestedUnique</td><td>100</td></tr></table>After</td></tr></table></main>",
        "https://example.test/a",
    )
    assert out["text"] == "Body"
    assert out["tables"][0]["rows"] == [["Outer", "Before After"]]
    assert out["tables"][1]["rows"] == [["NestedUnique", "100"]]


def test_row_cell_table_limits_and_precise_truncation_locators():
    html = (
        "<main>"
        + "".join(
            "<table>"
            + "".join("<tr>" + "<td>x</td>" * 31 + "</tr>" for _ in range(101))
            + "</table>"
            for _ in range(21)
        )
        + "</main>"
    )
    out = extract_readable(html, "https://example.test/a")
    assert len(out["tables"]) <= 20
    assert all(
        len(table["rows"]) <= 100 and all(len(row) <= 30 for row in table["rows"])
        for table in out["tables"]
    )
    assert out["tables_truncated"]
    assert any("cells[30:]" in locator for locator in out["truncations"])
    assert len(out["truncations"]) <= 100


def test_download_and_link_error_limits_and_long_utf8_metadata():
    import json

    from app.sources.readable import OUTPUT_MAX_BYTES

    html = "<title>" + "🙂" * 10000 + "</title><main>"
    html += "".join(f'<a href="http://[invalid{i}">manual</a>' for i in range(100))
    html += (
        "".join(f'<a href="/manual{i}.pdf?x={"a"*3000}">manual</a>' for i in range(100)) + "</main>"
    )
    out = extract_readable(html, "https://example.test/a")
    assert len(out["downloads"]) <= 50 and out["downloads_truncated"]
    assert len(out["link_errors"]) <= 20
    assert len(json.dumps(out, ensure_ascii=False).encode()) <= OUTPUT_MAX_BYTES
    assert out["source_url"] == "https://example.test/a"


@pytest.mark.parametrize("danawa", [False, True])
def test_final_product_envelope_cannot_be_reinflated_by_extra_specs(monkeypatch, danawa):
    import json

    from app.sources.readable import OUTPUT_MAX_BYTES

    url = "https://prod.danawa.com/item" if danawa else "https://example.test/item"
    html = "<h1>Product</h1><main><p>" + "가🙂" * 40000 + '</p><table class="spec_tbl">'
    html += (
        "".join(f'<tr><th>label-{i}</th><td>{"가🙂"*10000}</td></tr>' for i in range(200))
        + "</table></main>"
    )
    monkeypatch.setattr(
        product, "fetch", lambda target: FetchResult(target, 200, {}, html.encode())
    )
    out = product.fetch_product_source(url, include_raw=True)
    assert len(json.dumps(out, ensure_ascii=False).encode()) <= OUTPUT_MAX_BYTES
    assert out["requested_url"] == url and out["final_url"] == url
    assert out["claim_verification"] == "unverified"
    assert out["truncations"]


def test_failure_envelopes_are_bounded_even_for_oversized_input_and_error(monkeypatch):
    import json

    from app.sources.readable import OUTPUT_MAX_BYTES

    for fn in (sources.fetch_page_text, product.fetch_product_source):
        out = fn("invalid" * 100000)
        assert not out["success"]
        assert len(json.dumps(out, ensure_ascii=False).encode()) <= OUTPUT_MAX_BYTES

    def fail(url):
        raise FetchError("FETCH_FAILED", "failed " * 100000)

    monkeypatch.setattr(sources, "fetch", fail)
    out = sources.fetch_page_text("https://example.test/a")
    assert len(json.dumps(out, ensure_ascii=False).encode()) <= OUTPUT_MAX_BYTES


@pytest.mark.parametrize(
    "url", ["https://shop.example/p", "https://gall.dcinside.com/board/view/?id=a&no=1"]
)
def test_the_document_is_parsed_once_and_chrome_specs_are_still_read(monkeypatch, url):
    from app.sources import community, readable, specifications

    html = """<html><head><title>T</title></head><body>
    <header><table><tr><th>Weight</th><td>3 kg</td></tr></table></header>
    <main><p>Body</p><img src="/photo.jpg"></main></body></html>"""
    parsed, real = [], readable.BeautifulSoup

    def counting(markup, parser):
        parsed.append(markup)
        return real(markup, parser)

    for module in (readable, community, specifications):
        monkeypatch.setattr(module, "BeautifulSoup", counting)
    result = extract_readable(html, url)
    assert parsed == [html]
    # Specifications come from the whole page; text and tables leave out the header.
    assert result["spec_tables"][0]["rows"] == [["Weight", "3 kg"]]
    assert result["tables"] == [] and result["text"] == "Body"
    assert len(result["images"]) == 1
