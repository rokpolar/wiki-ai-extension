"""Manufacturer gallery hints. Extraction adapters never approve identity or rights."""

from __future__ import annotations

import json
from typing import Protocol
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from app.plugin.photo_extract import extract_image_candidates as generic_candidates


class ImageSourceAdapter(Protocol):
    def supports(self, url: str) -> bool: ...
    def extract_candidates(self, html: str, url: str, identity: dict | None = None) -> list: ...
    def extract_product_identity(self, html: str) -> dict: ...


class GalleryAdapter:
    def __init__(self, name, domains, selectors):
        self.name, self.domains, self.selectors = name, domains, selectors

    def supports(self, url):
        host = (urlparse(url).hostname or "").casefold()
        return any(host == domain or host.endswith("." + domain) for domain in self.domains)

    def extract_candidates(self, html, url, identity=None):
        rows = generic_candidates(html, url, identity or {})
        soup = BeautifulSoup(html or "", "html.parser")
        gallery = set()
        for element in soup.select(self.selectors):
            for image in element.find_all(["img", "source", "a"]):
                for attr in (
                    "src",
                    "data-src",
                    "data-original",
                    "href",
                    "data-zoom-image",
                    "data-large_image",
                ):
                    if image.get(attr):
                        gallery.add(urljoin(url, image[attr]))
        for row in rows:
            row["adapter"] = self.name
            row["gallery_original"] = row["image_url"] in gallery
        # All observations survive for separate byte, identity and licence validation.
        return sorted(rows, key=lambda row: not row["gallery_original"])

    def extract_product_identity(self, html):
        from app.plugin.photo_extract import _is_product, _jsonld_nodes, _product_struct

        products = []
        for script in BeautifulSoup(html or "", "html.parser").find_all("script"):
            if "ld+json" not in (script.get("type") or ""):
                continue
            try:
                nodes = json.loads(script.string or script.get_text() or "")
            except json.JSONDecodeError:
                continue
            for node in _jsonld_nodes(nodes):
                if _is_product(node):
                    product = _product_struct(node)
                    if product and product not in products:
                        products.append(product)
        return {"products": products, "ambiguous": len(products) > 1}


ADAPTERS = [
    GalleryAdapter(
        "cooler_master", ("coolermaster.com",), ".product-gallery, .product-image, .primary-images"
    ),
    GalleryAdapter(
        "silverstone",
        ("silverstonetek.com", "silverstone.com.tw"),
        ".product-gallery, .product-images, #product_gallery",
    ),
    GalleryAdapter(
        "fsp",
        ("fsplifestyle.com", "fsp-group.com"),
        ".product-gallery, .product_slider, #product-images",
    ),
    GalleryAdapter(
        "seasonic",
        ("seasonic.com",),
        ".woocommerce-product-gallery, .product-gallery, .product-images",
    ),
]


def extract_image_candidates(html, url, identity):
    adapter = next((adapter for adapter in ADAPTERS if adapter.supports(url)), None)
    return (
        adapter.extract_candidates(html, url, identity)
        if adapter
        else generic_candidates(html, url, identity)
    )
