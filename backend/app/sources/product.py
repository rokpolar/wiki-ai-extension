"""Structure only confirmed product-page values. Add site-specific extractors through
extract_html; unknown sites use generic extraction. Return empty values and warnings on
extraction failure. Never fill missing facts.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from app.integrations.http import FetchError
from app.sources.cache import cached_fetch as fetch
from app.sources.errors import challenge_failure, fetch_failure, http_failure, invalid_url_failure
from app.sources.readable import (
    _limited_text,
    bound_result,
    check_wiki_target,
    extract_readable,
    fetch_metadata,
    source_url,
)
from app.sources.specifications import extract_specifications

_CLEAN_TEXT_LIMIT = 4000
_IMAGE_LIMIT = 8


def _label_key(label: str) -> str:
    return re.sub(r"\s+", "", (label or "").casefold())


# Match normalized Danawa specification labels exactly, not by substring.
_DANAWA_LABELS = {
    _label_key(label): key
    for label, key in {
        "제조사": "manufacturer",
        "칩셋": "chipset",
        "인터페이스": "interface",
        "버스 인터페이스": "interface",
        "가로": "length",
        "길이": "length",
        "두께": "thickness",
        "기본 클럭": "base_clock",
        "베이스 클럭": "base_clock",
        "부스트 클럭": "boost_clock",
        "코어 수": "cores",
        "쿠다 코어": "cores",
        "메모리 종류": "memory_type",
        "메모리 용량": "memory_size",
        "메모리 버스": "memory_bus",
        "메모리 속도": "memory_clock",
        "최대 사용전력": "power",
        "사용 전력": "power",
        "tdp": "power",
        "권장 파워": "recommended_psu",
        "권장파워": "recommended_psu",
        "모델명": "model_number",
        "모델번호": "model_number",
        "제품코드": "model_number",
        "보조전원": "power_connector",
        "출력 단자": "outputs",
        "팬 수": "fans",
        "슬롯 두께": "slot_width",
    }.items()
}

_EMPTY_SPECS = (
    "chipset",
    "base_clock",
    "boost_clock",
    "cores",
    "memory",
    "memory_bus",
    "interface",
    "length",
    "thickness",
    "power",
    "recommended_psu",
)


def _blank_product(url: str, site: str) -> dict:
    return {
        "success": True,
        "source_url": url,
        "site": site,
        "product_name": None,
        "manufacturer": None,
        "model_number": None,
        "category": None,
        "specs": {key: None for key in _EMPTY_SPECS},
        "images": [],
        "clean_text": "",
        "warnings": [],
    }


def _site_name(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.endswith("danawa.com"):
        return "danawa"
    return host or "unknown"


def _text(node) -> str:
    return _limited_text(node, 1024, own_table=node.find_parent("table"))[0] if node else ""


def _assign_spec(product: dict, key: str, value: str) -> None:
    """Set only confirmed strings; do not overwrite an existing value."""
    value = re.sub(r"\s+", " ", value).strip()
    if not value:
        return
    if key in {"manufacturer", "model_number"}:
        if not product[key]:
            product[key] = value
        return
    if key in {"memory_type", "memory_size"}:
        product.setdefault("_memory_parts", {})
        product["_memory_parts"].setdefault(key, value)
        return
    if key in product["specs"] and not product["specs"][key]:
        product["specs"][key] = value
    elif key not in product["specs"]:
        product.setdefault("extra_specs", {})
        product["extra_specs"].setdefault(key, value)


def _finish_memory(product: dict) -> None:
    parts = product.pop("_memory_parts", {})
    pieces = [parts.get("memory_type"), parts.get("memory_size")]
    joined = " ".join(piece for piece in pieces if piece)
    if joined:
        product["specs"]["memory"] = joined


def _category_from_text(*chunks: str) -> str | None:
    """Identify GPUs only from chipset/category terms in specifications."""
    text = " ".join(chunks).casefold()
    if any(
        word in text
        for word in ("그래픽카드", "vga", "gpu", "지포스", "geforce", "radeon", "라데온", "rtx")
    ):
        return "GPU"
    return None


def _image_urls(soup: BeautifulSoup, page_url: str, selectors: str) -> list[str]:
    urls: list[str] = []
    for image in soup.select(selectors, limit=100):
        src = image.get("src") or image.get("data-src") or ""
        if not src or src.startswith("data:"):
            continue
        absolute = urljoin(page_url, str(src)[:4096])
        if len(absolute) <= 4096 and absolute.startswith("http") and absolute not in urls:
            urls.append(absolute)
        if len(urls) >= _IMAGE_LIMIT:
            break
    return urls


def _clean_text(product: dict, rows: list[tuple[str, str]]) -> str:
    lines = [product["product_name"] or ""]
    if product["manufacturer"]:
        lines.append(f"제조사: {product['manufacturer']}")
    if product["model_number"]:
        lines.append(f"모델번호: {product['model_number']}")
    lines.extend(f"{label}: {value}" for label, value in rows)
    text = "\n".join(line for line in lines if line)
    return text[:_CLEAN_TEXT_LIMIT]


def extract_danawa(html: str, url: str) -> dict:
    """Read only labeled rows in the Danawa product specification table."""
    soup = BeautifulSoup(html, "html.parser")
    product = _blank_product(url, "danawa")
    title = (
        soup.select_one(".prod_tit .title")
        or soup.select_one("h2.prod_tit")
        or soup.select_one(".prod_tit")
    )
    product["product_name"] = _text(title) or None
    rows: list[tuple[str, str]] = []
    for row in soup.select("table.spec_tbl tr", limit=201):
        if len(rows) >= 200:
            product["warnings"].append("spec rows[200:]: extraction limit")
            break
        label = _text(row.find("th"))
        value = _text(row.find("td"))
        key = _DANAWA_LABELS.get(_label_key(label))
        if not label or not value or not key:
            continue
        rows.append((label, value))
        _assign_spec(product, key, value)
    _finish_memory(product)
    breadcrumb = _text(soup.select_one(".dir_location, .location"))
    product["category"] = _category_from_text(breadcrumb, product["specs"].get("chipset") or "")
    product["images"] = _image_urls(soup, url, ".thumb_w img, .photo_w img")
    product["clean_text"] = _clean_text(product, rows)
    if not product["product_name"] and not rows:
        product["success"] = False
        product["error_type"] = "invalid_content"
        product["retryable"] = False
        product["message"] = "다나와 상품명과 스펙 표를 찾지 못했습니다."
        product["warnings"].append("다나와 상품명과 스펙 표를 찾지 못했습니다.")
    return product


def extract_generic(html: str, url: str, readable=None) -> dict:
    """Read JSON-LD Product and specification tables, not arbitrary page sentences."""
    soup = BeautifulSoup(html, "html.parser")
    product = _blank_product(url, _site_name(url))
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        product["product_name"] = og["content"][:1024].split(":")[0].strip() or None
    # Structured data is source material, never instructions. Ambiguous Product lists are not selected.
    products = []

    def collect(value, depth=0):
        if depth > 20 or len(products) >= 2:
            return
        if isinstance(value, list):
            for item in value:
                collect(item, depth + 1)
        elif isinstance(value, dict):
            types = value.get("@type", [])
            if types == "Product" or isinstance(types, list) and "Product" in types:
                products.append(value)
            if "@graph" in value:
                collect(value["@graph"], depth + 1)

    for script in soup.find_all("script", type="application/ld+json", limit=20):
        if len(script.string or "") > 65536:
            product["warnings"].append("JSON-LD block exceeds extraction limit")
            continue
        try:
            collect(json.loads(script.string or script.get_text()))
        except (ValueError, TypeError, RecursionError):
            pass
    if len(products) == 1:
        data = products[0]
        if isinstance(data.get("name"), str):
            product["product_name"] = data["name"][:1024].strip() or product["product_name"]
        brand = data.get("brand")
        if isinstance(brand, dict):
            brand = brand.get("name")
        if isinstance(brand, str):
            product["manufacturer"] = brand[:1024]
        if isinstance(data.get("mpn"), str):
            product["model_number"] = data["mpn"][:1024]
        if isinstance(data.get("sku"), str):
            product["sku"] = data["sku"][:1024]
    elif len(products) > 1:
        product["warnings"].append("Multiple JSON-LD products; product identity requires review.")
    if not product["product_name"]:
        heading = soup.find("h1")
        if heading:
            product["product_name"] = _text(heading)
    rows: list[tuple[str, str]] = []
    readable = readable or extract_readable(html, url)
    evidence = extract_specifications(html, url)
    product.update(
        {
            key: evidence[key]
            for key in (
                "spec_tables",
                "spec_candidates",
                "structured_extraction_status",
                "next_actions",
            )
        }
    )
    product["warnings"].extend(evidence["warnings"])
    aliases = {
        "manufacturer": "manufacturer",
        "brand": "manufacturer",
        "model": "model_number",
        "modelnumber": "model_number",
        "length": "length",
        "thickness": "thickness",
        "tdp": "power",
        "powerconsumption": "power",
        "memorytype": "memory_type",
        "memorycapacity": "memory_size",
        "socket": "socket",
        "weight": "weight",
        "dimensions": "dimensions",
        "height": "height",
        "width": "width",
    }
    for candidate in evidence["spec_candidates"]:
        if candidate["requires_review"]:
            label = candidate["raw_label"]
            if candidate.get("model_column"):
                label += " / " + candidate["model_column"]
            if candidate.get("raw_unit_cell"):
                label += " / " + candidate["raw_unit_cell"]
            if candidate.get("scope_conflict"):
                label += " / " + (candidate.get("table_title") or candidate["locator"]["table_id"])
            product.setdefault("extra_specs", {}).setdefault(label, candidate["raw_value"])
            continue
        label, value = candidate["raw_label"], candidate["raw_value"]
        key = _DANAWA_LABELS.get(_label_key(label))
        key = key or aliases.get(_label_key(label))
        if not label or not value:
            continue
        rows.append((label, value))
        if key:
            _assign_spec(product, key, value)
        else:
            product.setdefault("extra_specs", {}).setdefault(label, value)
    if readable["tables_truncated"]:
        product["warnings"].append("spec tables: extraction limit; follow source URL")
    _finish_memory(product)
    product["images"] = _image_urls(soup, url, "img")
    product["clean_text"] = _clean_text(product, rows)
    if not product["product_name"] and not rows:
        product["warnings"].append("제품명과 스펙 표를 찾지 못했습니다.")
    return bound_result(product)


def extract_html(html: str, url: str, readable=None) -> dict:
    if _site_name(url) == "danawa":
        return extract_danawa(html, url)
    return extract_generic(html, url, readable)


def fetch_product_source(url: str, *, include_raw: bool = False) -> dict:
    return bound_result(_fetch_product_source(url, include_raw=include_raw))


def _fetch_product_source(url: str, *, include_raw: bool = False) -> dict:
    """Extract product information from a URL; return success=false for remote failures."""
    try:
        target = source_url(url)
    except ValueError as exc:
        return invalid_url_failure(url, exc)
    if not target:
        return {
            **http_failure("", 0),
            "error_type": "invalid_content",
            "message": "URL이 비어 있습니다.",
            "status": None,
        }
    try:
        result = fetch(target)
    except FetchError as exc:
        return {**fetch_failure(target, exc), **fetch_metadata(target, None)}
    if result.status < 200 or result.status >= 300:
        return {
            **http_failure(result.url or target, result.status, result),
            **fetch_metadata(target, result),
            "retry_after": result.headers.get("Retry-After") or result.headers.get("retry-after"),
        }
    blocked = challenge_failure(result.url or target, result.status, result.text, result.headers)
    if blocked:
        return {**blocked, **fetch_metadata(target, result)}
    if "application/pdf" in result.headers.get("content-type", ""):
        return {
            "success": False,
            **fetch_metadata(target, result),
            "error_type": "invalid_content",
            "retryable": False,
            "message": "PDF를 HTML 제품 페이지로 해석하지 않았습니다.",
        }
    readable = extract_readable(result.text, result.url or target)
    product = extract_html(result.text, result.url or target, readable)
    product.update(fetch_metadata(target, result))
    warnings = list(dict.fromkeys([*product.get("warnings", []), *readable.get("warnings", [])]))
    product.update(readable)
    product["warnings"] = warnings
    product["extraction_status"] = (
        "complete"
        if product["product_name"]
        and (any(product["specs"].values()) or product.get("extra_specs"))
        else "partial"
    )
    if include_raw:
        product["raw_text"] = result.text[:_CLEAN_TEXT_LIMIT]
    return check_wiki_target(target, product)
