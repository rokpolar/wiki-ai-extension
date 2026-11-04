"""Dependency-free seed validation shared by the server and the Excel exporter."""

import re
import unicodedata
from urllib.parse import urlsplit

SEED_FIELDS = {
    "seed_id",
    "source_row",
    "category",
    "manufacturer",
    "product_name",
    "model",
    "official_source_url",
    "wiki_match_title",
    "queue_action",
}
SEED_CATEGORIES = {
    "case",
    "motherboard",
    "cpu_cooler",
    "fan",
    "psu",
    "gpu",
    "cpu",
    "ram",
    "ssd",
    "accessory",
}


def identity_key(value):
    """Keep Unicode letters, digits and version separators; discard presentation punctuation."""
    text = unicodedata.normalize("NFKC", value or "").casefold()
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", "", text)
    return "".join(c for c in text if c.isalnum() or c in ".+")


def validate_manifest(manifest):
    """Validate the portable v1 contract before either importing or writing a bundle."""
    if not isinstance(manifest, dict) or set(manifest) != {"version", "source", "products"}:
        raise ValueError("invalid_seed_manifest")
    if type(manifest["version"]) is not int or manifest["version"] != 1:
        raise ValueError("invalid_seed_version")
    source = manifest["source"]
    if not isinstance(source, dict) or set(source) != {"filename", "sha256", "sheet"}:
        raise ValueError("invalid_seed_source")
    if (
        not isinstance(source["filename"], str)
        or not 1 <= len(source["filename"]) <= 255
        or not isinstance(source["sha256"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", source["sha256"])
        or source["sheet"] != "Seed products"
    ):
        raise ValueError("invalid_seed_source")
    products = manifest["products"]
    if not isinstance(products, list) or not 1 <= len(products) <= 1000:
        raise ValueError("invalid_seed_products")
    rows, identities = set(), set()
    for p in products:
        if not isinstance(p, dict) or set(p) != SEED_FIELDS:
            raise ValueError("invalid_seed_product_fields")
        row = p["source_row"]
        if type(row) is not int or not 2 <= row <= 1_048_576:
            raise ValueError("invalid_seed_row")
        for key in SEED_FIELDS - {"source_row"}:
            maximum = 2048 if key == "official_source_url" else 100 if key == "seed_id" else 255
            if not isinstance(p[key], str) or p[key] != p[key].strip() or len(p[key]) > maximum:
                raise ValueError("invalid_seed_text")
        if p["category"] not in SEED_CATEGORIES or p["queue_action"] not in {
            "new_draft_candidate",
            "update_review",
        }:
            raise ValueError("invalid_seed_category_or_action")
        if (
            not all(identity_key(p[key]) for key in ("manufacturer", "model"))
            or not p["product_name"]
        ):
            raise ValueError("seed_identity_required")
        if p["seed_id"] != f"seed:{source['sha256'][:16]}:{row}":
            raise ValueError("seed_id_source_mismatch")
        if p["official_source_url"]:
            parsed = urlsplit(p["official_source_url"])
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
                raise ValueError("invalid_source_url")
        identity = (p["category"], identity_key(p["manufacturer"]), identity_key(p["model"]))
        if row in rows or identity in identities:
            raise ValueError("duplicate_seed_product")
        rows.add(row)
        identities.add(identity)
