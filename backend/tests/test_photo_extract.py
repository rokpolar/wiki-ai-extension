"""Offline HTML observations keep candidate identity and rights scoped to each image."""

import json

import pytest

from app.plugin.photo_extract import extract_image_candidates

PAGE = "https://maker.example/product/unit/"
IDENTITY = {"model": "Unit 750", "model_number": "U-750"}


def extract(html):
    return extract_image_candidates(html, PAGE, IDENTITY)


@pytest.mark.parametrize(
    "html,expected",
    [
        ('<img src="/one.png">', {"/one.png"}),
        ('<img srcset="/one.png 1x, /two.png 2x">', {"/one.png", "/two.png"}),
        ('<img data-src="/one.png">', {"/one.png"}),
        ('<img data-original="/one.png">', {"/one.png"}),
        ('<img data-lazy-src="/one.png">', {"/one.png"}),
        ('<img data-srcset="/one.png 400w, /two.png 800w">', {"/one.png", "/two.png"}),
        ('<img data-lazy-srcset="/one.png 400w, /two.png 800w">', {"/one.png", "/two.png"}),
        (
            '<picture><source srcset="/one.webp 800w"><img src="/two.png"></picture>',
            {"/one.webp", "/two.png"},
        ),
        ('<meta property="og:image" content="/one.png">', {"/one.png"}),
        (
            '<figure><a href="/original.png"><img src="/thumb.png"></a></figure>',
            {"/original.png", "/thumb.png"},
        ),
        ('<a download href="/original.png">Download official image</a>', {"/original.png"}),
    ],
)
def test_supported_image_sources(html, expected):
    assert {c["image_url"] for c in extract(html)} == {
        "https://maker.example" + path for path in expected
    }


@pytest.mark.parametrize(
    "image", ["/one.png", ["/one.png"], {"@type": "ImageObject", "contentUrl": "/one.png"}]
)
def test_jsonld_product_image_shapes(image):
    data = {"@graph": [{"@type": "Product", "name": "Unit 750", "sku": "U-750", "image": image}]}
    rows = extract('<script type="application/ld+json">' + json.dumps(data) + "</script>")
    assert len(rows) == 1
    assert rows[0]["structured"]["model_number"] == "U-750"
    assert rows[0]["direct_product_image"] is True


def test_page_product_cannot_identify_unrelated_image():
    data = {"@type": "Product", "name": "Unit 750", "sku": "U-750", "image": "/one.png"}
    rows = extract(
        '<img src="/other.png"><script type="application/ld+json">' + json.dumps(data) + "</script>"
    )
    other = next(r for r in rows if r["image_url"].endswith("/other.png"))
    assert other["structured"] == {}
    assert not other["direct_product_image"]
    assert "U-750" not in other["models"]


def test_dedup_keeps_sources_without_copying_neighbor_identity():
    rows = extract(
        '<meta property="og:image" content="/one.png"><article><img src="/one.png" alt="U-750"></article><article><img src="/other.png" alt="U-850"></article>'
    )
    assert len(rows) == 2
    one = next(r for r in rows if r["image_url"].endswith("/one.png"))
    other = next(r for r in rows if r["image_url"].endswith("/other.png"))
    assert len(one["extraction_sources"]) >= 2
    assert "U-750" not in other["caption"]


def test_bad_urls_and_malformed_jsonld():
    rows = extract(
        '<img src=""><img src="data:image/gif;base64,a"><img src="javascript:x"><img src="https://user:secret@cdn.example/a.jpg"><script type="application/ld+json">{broken</script><img src="/real.png">'
    )
    assert [r["image_url"] for r in rows] == ["https://maker.example/real.png"]


def test_footer_license_is_not_an_image_license():
    rows = extract(
        '<article><img src="/one.png" alt="U-750"></article><footer>Photo by Maker <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></footer>'
    )
    assert rows[0]["license_url"] == ""
    assert rows[0]["rights_holder"] == ""


def test_image_local_license_and_credit_are_preserved():
    rows = extract(
        '<figure><img src="/one.png"><figcaption>U-750 Photo by Maker <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></figcaption></figure>'
    )
    assert rows[0]["rights_holder"] == "Maker"
    assert rows[0]["license_name"] == "CC BY 4.0"
    assert rows[0]["direct_product_image"]


def test_tracking_pixel_does_not_hide_later_lazy_product():
    rows = extract('<img src="/1x1.gif"><img data-src="/one.png" alt="U-750">')
    assert len(rows) == 2
    assert next(r for r in rows if r["image_url"].endswith("/one.png"))["direct_product_image"]


def test_navigation_text_is_not_product_evidence():
    rows = extract('<nav>U-750 <img src="/ad.png" alt="Sale"></nav>')
    assert not rows[0]["direct_product_image"]


def test_bad_port_and_malformed_host_do_not_abort_extraction():
    rows = extract(
        '<img src="https://cdn.example:invalid/a.png"><img src="https://[bad/a.png"><img src="/good.png">'
    )
    assert [row["image_url"] for row in rows] == ["https://maker.example/good.png"]


def test_srcset_cdn_commas_and_silicon_names_are_not_ui_assets():
    rows = extract(
        '<img srcset="https://cdn.example/c_limit,f_auto/photo.png 1x, /silicon-power.png 2x">'
    )
    assert {row["image_url"] for row in rows} == {
        "https://cdn.example/c_limit,f_auto/photo.png",
        "https://maker.example/silicon-power.png",
    }
    assert not any(row["quality_hints"] for row in rows)
