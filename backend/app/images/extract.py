"""Collect image candidates from a fetched page without network or selection.

Observations stay image-local. Requested identity is never copied onto an image
unless that name or number is present in the local caption, or JSON-LD lists
that exact image on the product.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

_COLOR_WORDS = ("블랙", "화이트", "실버", "레드", "블루", "black", "white", "silver", "red", "blue")
_HINT_WORDS = ("logo", "icon", "banner", "pixel", "placeholder")
_IMAGE_EXT = re.compile(r"\.(?:jpe?g|png|gif|webp|avif|svg|bmp|tiff?)(?:$)", re.I)
_IMAGE_QUERY = re.compile(
    r"(?:^|&)(?:format|ext|type|f)=(jpe?g|png|gif|webp|avif|svg|bmp)(?:&|$)",
    re.I,
)
_CHROME_TOKENS = {
    "nav",
    "navbar",
    "footer",
    "header",
    "menu",
    "breadcrumb",
    "sidebar",
    "site-footer",
    "site-header",
}
_URL_ATTRS = (
    "src",
    "data-src",
    "data-original",
    "data-lazy-src",
    "data-zoom-image",
    "data-large_image",
    "data-full",
    "data-image-url",
)
_SRCSET_ATTRS = ("srcset", "data-srcset", "data-lazy-srcset")
_CREDIT = re.compile(
    r"(?:photo|photograph|image|picture)\s+by\s+(.+?)(?=\s+(?:cc\b|licensed\b|under\b)|$)",
    re.I,
)
_COPYRIGHT = re.compile(
    r"(?:©|copyright)\s+(.+?)(?=\s+(?:cc\b|licensed\b|under\b)|$)",
    re.I,
)


def extract_image_candidates(html, url, identity):
    """Return every unique http(s) image candidate observed on the page."""
    if isinstance(html, bytes):
        html = html.decode("utf-8", "replace")
    html = html if isinstance(html, str) else ""
    identity = identity if isinstance(identity, dict) else {}
    page_url = url if isinstance(url, str) else ""
    soup = BeautifulSoup(html, "html.parser")
    base_tag = soup.find("base", href=True)
    base = (accept_url(page_url, base_tag["href"]) if base_tag else None) or page_url

    order = []
    found = {}
    linked = {}

    def add(raw, source, node=None, caption_hint=""):
        resolved = accept_url(base, raw)
        if not resolved:
            return
        slot = found.get(resolved)
        if slot is None:
            slot = {
                "image_url": resolved,
                "sources": [],
                "nodes": [],
                "jsonld_caption": "",
            }
            found[resolved] = slot
            order.append(resolved)
        if source not in slot["sources"]:
            slot["sources"].append(source)
        if node is not None and all(node is not item for item in slot["nodes"]):
            slot["nodes"].append(node)
        hint = " ".join((caption_hint or "").split())
        if hint and not slot["jsonld_caption"]:
            slot["jsonld_caption"] = hint[:500]

    for element in soup.find_all(True):
        name = element.name
        if name == "meta":
            prop = (element.get("property") or element.get("name") or "").strip().casefold()
            if prop == "og:image" and element.get("content"):
                add(element["content"], "meta:og:image")
        elif name == "script" and "ld+json" in (element.get("type") or "").casefold():
            _consume_jsonld(element, add, linked)
        elif name == "img":
            _consume_img(element, add)
        elif name == "source":
            parent = element.parent
            prefix = "picture" if parent is not None and parent.name == "picture" else "source"
            _consume_urls(element, prefix, add, element)
        elif name == "a" and not element.find("img") and _explicit_image_link(base, element):
            add(element.get("href"), "a:download", element)

    linked = _remap_products(linked, base)
    results = []
    for key in order:
        slot = found[key]
        results.append(_finalize(slot, linked.get(key) or [], html, page_url, identity))
    return results


def _consume_img(image, add):
    _consume_urls(image, "img", add, image)
    parent = image.parent
    if parent is None or parent.name != "a" or not parent.get("href"):
        return
    href = parent.get("href")
    if _anchor_is_image(parent, href):
        add(href, "a:parent", image)


def _anchor_is_image(anchor, raw):
    """Parent originals and download anchors, not ordinary product-page links."""
    probe = raw or ""
    path = urlsplit(probe).path if "://" in probe or probe.startswith("//") else probe
    if _IMAGE_EXT.search(path.split("?", 1)[0].split("#", 1)[0]):
        return True
    if anchor is not None and anchor.has_attr("download"):
        return True
    return False


def _explicit_image_link(base, anchor):
    raw = anchor.get("href") or ""
    resolved = accept_url(base, raw)
    if not resolved or not _likely_image(resolved):
        return False
    text = " ".join(anchor.get_text(" ", strip=True).split()).casefold()
    rel = (
        " ".join(anchor.get("rel") or []).casefold()
        if isinstance(anchor.get("rel"), list)
        else str(anchor.get("rel") or "").casefold()
    )
    return bool(
        anchor.has_attr("download")
        or "download" in text
        or "원본" in text
        or "original" in text
        or "download" in rel
        or _IMAGE_EXT.search(urlsplit(resolved).path)
    )


def _consume_urls(element, prefix, add, node):
    for attr in _URL_ATTRS:
        if element.get(attr):
            add(element.get(attr), f"{prefix}:{attr}", node)
    for attr in _SRCSET_ATTRS:
        for raw in _srcset_urls(element.get(attr)):
            add(raw, f"{prefix}:{attr}", node)


def _consume_jsonld(script, add, linked):
    try:
        payload = json.loads(script.string or script.get_text() or "")
    except (TypeError, json.JSONDecodeError):
        return
    for node in _jsonld_nodes(payload):
        if not _is_product(node):
            continue
        structured = _product_struct(node)
        for raw, caption in _iter_images(node.get("image")):
            add(raw, "jsonld:Product.image", caption_hint=caption)
            # Attachment is by the URL add() accepts; recompute the same key.
            accepted = raw
            _remember_link(linked, accepted, structured)


def _remember_link(linked, raw, structured):
    """Defer canonicalization to accept_url by storing the raw value temporarily.

    Caller must pass the unresolved string. Finalization remaps after accept.
    """
    if not structured:
        bucket = linked.setdefault(raw, [])
        if structured not in bucket:
            bucket.append(structured)
        return
    bucket = linked.setdefault(raw, [])
    if structured not in bucket:
        bucket.append(structured)


def _jsonld_nodes(payload):
    if isinstance(payload, list):
        for item in payload:
            yield from _jsonld_nodes(item)
        return
    if not isinstance(payload, dict):
        return
    yield payload
    graph = payload.get("@graph")
    if isinstance(graph, (list, dict)):
        yield from _jsonld_nodes(graph)


def _is_product(node):
    kind = node.get("@type")
    kinds = kind if isinstance(kind, list) else [kind]
    for item in kinds:
        if not item:
            continue
        token = str(item).casefold().rsplit("/", 1)[-1].rsplit(":", 1)[-1]
        if token in {"product", "individualproduct"}:
            return True
    return False


def _iter_images(value):
    if isinstance(value, str):
        yield value, ""
        return
    if isinstance(value, list):
        for item in value:
            yield from _iter_images(item)
        return
    if not isinstance(value, dict):
        return
    caption = str(value.get("caption") or value.get("description") or "")
    urls = [value.get(key) for key in ("contentUrl", "url") if isinstance(value.get(key), str)]
    if urls:
        for item in dict.fromkeys(urls):
            yield item, caption
        return
    if "image" in value:
        yield from _iter_images(value["image"])


def _product_struct(node):
    model = node.get("model") or ""
    number = node.get("sku") or node.get("mpn") or ""
    color = node.get("color") or ""
    if isinstance(model, dict):
        model = model.get("name") or ""
    if isinstance(number, dict):
        number = number.get("value") or number.get("name") or ""
    if isinstance(color, list):
        color = next((item for item in color if isinstance(item, str) and item.strip()), "")
    if isinstance(color, dict):
        color = color.get("name") or ""
    model = str(model).strip()
    number = str(number).strip()
    color = str(color).strip()
    # A marketing name plus SKU are one product, not two models.
    if not model and not number:
        model = str(node.get("name") or "").strip()
    if not (model or number or color):
        return {}
    brand = node.get("brand") or node.get("manufacturer") or ""
    if isinstance(brand, dict):
        brand = brand.get("name") or ""
    return {
        "model": model,
        "model_number": number,
        "sku": str(node.get("sku") or ""),
        "mpn": str(node.get("mpn") or ""),
        "color": color,
        "manufacturer": str(brand),
    }


def _finalize(slot, products, html, page_url, identity):
    node = _context_node(slot["nodes"])
    scope = None if node is None or _in_footer(node) else _scope(node)
    caption = _caption(node, scope)
    if not caption:
        caption = slot["jsonld_caption"]
    links, license_url, license_name = _links_and_license(scope, node, page_url)
    holder = (
        _image_credit(caption)
        if scope is not None or (node is not None and node.name == "img")
        else ""
    )
    if scope is None and node is not None and node.name == "img" and _in_footer(node):
        holder = ""
    distinct = _distinct(products)
    ambiguous = len(distinct) > 1
    structured = {} if ambiguous or not distinct else distinct[0]
    models = _models(structured, caption, identity, ambiguous)
    direct = _direct(structured, caption, identity, ambiguous)
    basis = _basis_type(license_url)
    return {
        "image_url": slot["image_url"],
        "source_page_url": page_url,
        "html": html,
        "caption": caption[:500],
        "page_text": caption[:500],
        "links": links,
        "models": models,
        "colors": _colors(caption, structured, ambiguous),
        "structured": structured,
        "shared_product_identities": distinct if ambiguous else [],
        "license_url": license_url,
        "license_name": license_name,
        "rights_holder": holder,
        "reuse_basis": license_name if license_url else "",
        "reuse_basis_type": basis,
        "attribution_text": caption[:240] if holder and license_url else "",
        "direct_product_image": direct,
        "source_kind": "external",
        "extraction_sources": list(slot["sources"]),
        "quality_hints": _quality_hints(slot["image_url"], slot["nodes"]),
    }


def _context_node(nodes):
    for node in nodes:
        if getattr(node, "name", None) == "img":
            return node
    return nodes[0] if nodes else None


def _scope(node):
    current = node
    for _ in range(6):
        parent = getattr(current, "parent", None)
        if parent is None or not getattr(parent, "name", None):
            return None
        if parent.name in {"body", "html", "[document]", "main"} or _is_chrome(parent):
            return None
        if len(parent.find_all("img")) > 1:
            return None
        text = " ".join(parent.get_text(" ", strip=True).split())
        cardish = parent.name in {"figure", "article", "li", "p"} or _is_card(parent)
        if cardish or (parent.name in {"div", "section", "span"} and text):
            if parent.name == "figure" or _is_card(parent) or len(text) <= 700:
                return parent
            return None
        current = parent
    return None


def _caption(node, scope):
    parts = []
    if node is not None and getattr(node, "name", None) == "img":
        for key in ("alt", "title"):
            value = " ".join((node.get(key) or "").split())
            if value and value not in parts:
                parts.append(value)
    elif node is not None and getattr(node, "name", None) == "a" and scope is not None:
        value = " ".join(node.get_text(" ", strip=True).split())
        if value:
            parts.append(value)
    if scope is not None:
        text = " ".join(scope.get_text(" ", strip=True).split())
        if text and not any(text in part or part in text for part in parts):
            parts.append(text)
        elif text and parts and all(part in text for part in parts):
            parts = [text]
    return " ".join(parts).strip()


def _links_and_license(scope, node, page_url):
    container = scope
    if container is None and node is not None:
        parent = getattr(node, "parent", None)
        if parent is not None and getattr(parent, "name", None) == "a" and not _in_footer(parent):
            container = parent
    links = []
    license_url = ""
    license_name = ""
    if container is None:
        return links, license_url, license_name
    base = page_url
    for anchor in container.find_all("a", href=True):
        href = accept_url(base, anchor.get("href"))
        if href and href not in links:
            links.append(href)
        if href and not license_url and _is_license(href):
            license_url = href
            license_name = " ".join(anchor.get_text(" ", strip=True).split())
    return links, license_url, license_name


def _models(structured, caption, identity, ambiguous):
    if ambiguous:
        return []
    number = (structured or {}).get("model_number") or ""
    model = (structured or {}).get("model") or ""
    if number:
        return [number]
    if model:
        return [model]
    target_number = str(identity.get("model_number") or identity.get("sku") or "").strip()
    target_name = str(identity.get("model") or "").strip()
    if target_number and _number_in(caption, target_number):
        return [target_number]
    if target_name and _name_in(caption, target_name):
        return [target_name]
    return []


def _direct(structured, caption, identity, ambiguous):
    if ambiguous:
        return False
    target_number = str(identity.get("model_number") or identity.get("sku") or "").strip()
    target_name = str(identity.get("model") or "").strip()
    if target_number and _number_in(caption, target_number):
        return True
    if target_name and _name_in(caption, target_name):
        return True
    if not structured:
        return False
    compact_number = compact_url_text(target_number)
    compact_name = compact_url_text(target_name)
    observed = {
        compact_url_text(structured.get("model_number")),
        compact_url_text(structured.get("model")),
    }
    observed.discard("")
    if compact_number and compact_number in observed:
        return True
    if compact_name and (
        compact_name in observed
        or any(compact_name in item or item in compact_name for item in observed)
    ):
        return True
    return False


def _colors(caption, structured, ambiguous):
    found = []
    lowered = caption.casefold()
    for word in _COLOR_WORDS:
        if word.casefold() in lowered:
            found.append(word)
    color = "" if ambiguous else (structured or {}).get("color") or ""
    if color and color.casefold() not in {item.casefold() for item in found}:
        found.append(color)
    return found


def _quality_hints(url, nodes):
    blob = urlsplit(url).path.rsplit("/", 1)[-1].casefold()
    for node in nodes:
        blob += " " + _class_text(node).casefold()
        parent = getattr(node, "parent", None)
        if parent is not None and not _is_chrome(parent):
            blob += " " + _class_text(parent).casefold()
    return [
        word
        for word in _HINT_WORDS
        if re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?:[0-9]+)?(?![a-z0-9])", blob)
    ]


def _image_credit(caption):
    text = " ".join((caption or "").split())
    match = _CREDIT.search(text) or _COPYRIGHT.search(text)
    if not match:
        return ""
    return match.group(1).strip(" \"'")[:80]


def _distinct(products):
    chosen = []
    for product in products:
        if product and product not in chosen:
            chosen.append(product)
    return chosen


def _number_in(caption, number):
    if not caption or not number:
        return False
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(number) + r"(?![a-z0-9])", caption, re.I))


def _name_in(caption, name):
    return _number_in(caption, name)


def compact_url_text(value):
    return re.sub(r"[^a-z0-9]+", "", (value or "").casefold())


def _basis_type(license_url):
    if "creativecommons.org/licenses/" in license_url:
        return "creative_commons"
    if "creativecommons.org/publicdomain/" in license_url:
        return "public_domain"
    return "unknown"


def _is_license(url):
    return "creativecommons.org/licenses/" in url or "creativecommons.org/publicdomain/" in url


def _is_chrome(node):
    name = getattr(node, "name", None)
    if name in {"nav", "footer", "header", "main"}:
        return True
    tokens = set(_class_text(node).casefold().replace("_", "-").split())
    return bool(tokens & _CHROME_TOKENS)


def _is_card(node):
    classes = _class_text(node).casefold().replace("_", "-")
    tokens = set(classes.split())
    if tokens & {"card", "tile", "thumb"}:
        return True
    return "product-card" in classes or "gallery-item" in classes or "product-item" in classes


def _in_footer(node):
    current = node
    while current is not None and getattr(current, "name", None):
        if current.name == "footer":
            return True
        if "footer" in set(_class_text(current).casefold().split()):
            return True
        current = current.parent
    return False


def _class_text(node):
    if not getattr(node, "get", None):
        return ""
    classes = node.get("class")
    if isinstance(classes, list):
        text = " ".join(str(item) for item in classes)
    else:
        text = str(classes or "")
    ident = str(node.get("id") or "")
    return f"{text} {ident}".strip()


def _srcset_urls(value):
    # Commas within a URL (e.g. an image CDN transformation) are not separators.
    text = str(value or "")
    index = 0
    urls = []
    while index < len(text):
        while index < len(text) and (text[index].isspace() or text[index] == ","):
            index += 1
        start = index
        while index < len(text) and not text[index].isspace():
            index += 1
        token = text[start:index]
        if token:
            urls.append(token.rstrip(","))
        if token.endswith(","):
            continue
        while index < len(text) and text[index] != ",":
            index += 1
    return urls


def _likely_image(url):
    path = urlsplit(url).path
    if _IMAGE_EXT.search(path):
        return True
    return bool(_IMAGE_QUERY.search(urlsplit(url).query))


def accept_url(base, raw):
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or any(char.isspace() for char in text):
        return None
    lowered = text.casefold()
    if lowered.startswith(("data:", "javascript:", "blob:", "about:", "mailto:")):
        return None
    try:
        absolute = urljoin(base or "", text)
        parts = urlsplit(absolute)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.casefold()
    if scheme not in {"http", "https"}:
        return None
    if parts.username or parts.password or "@" in parts.netloc:
        return None
    host = parts.hostname
    if not host:
        return None
    netloc = host.casefold()
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def _remap_products(linked, base):
    mapped = {}
    for raw, products in linked.items():
        resolved = accept_url(base, raw)
        if not resolved:
            continue
        bucket = mapped.setdefault(resolved, [])
        for product in products:
            if product not in bucket:
                bucket.append(product)
    return mapped
