"""Decide whether an existing page already identifies a product under a shorter title.

Only stored identity counts as evidence. The title alone, or how alike two strings
look, never proves two products are the same.
"""

import re

from app.products.normalize import identity_key

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_SCOPE = ("hardware_revision", "variant")


def full_name(record, *, with_manufacturer=True):
    """Manufacturer, model, hardware revision and variant joined by spaces, empty parts left out."""
    parts = [record.get("model"), *map(record.get, _SCOPE)]
    if with_manufacturer:
        parts.insert(0, record.get("manufacturer"))
    return " ".join(str(part) for part in parts if part)


def title_names_product(title, record):
    key = identity_key(title)
    return key in {identity_key(record["model"]), identity_key(full_name(record))}


def maker_prefixes(manufacturer):
    """Identity keys of every contiguous run of the manufacturer's words, including ''."""
    words = [identity_key(word) for word in _TOKEN.findall(str(manufacturer or ""))]
    return {"".join(words[i:j]) for i in range(len(words)) for j in range(i, len(words) + 1)}


def strip_maker(key, manufacturer):
    """Drop the longest leading manufacturer word run, so "Fractal Terra" and
    "Fractal Design Terra" compare equal while every model token is kept.
    """
    for prefix in sorted(maker_prefixes(manufacturer), key=len, reverse=True):
        if prefix and key.startswith(prefix) and len(key) > len(prefix):
            return key[len(prefix) :]
    return key


def _short_title(title, record):
    """True when the title is the model after some of the manufacturer's own words."""
    key, model = identity_key(title), identity_key(record["model"])
    if not model or not key.endswith(model):
        return False
    return key[: -len(model)] in maker_prefixes(record["manufacturer"])


def _differs(left, right):
    return bool(left and right and identity_key(str(left)) != identity_key(str(right)))


def _contradiction(record, params, spec):
    stored = (spec or {}).get("identity") or {}
    if _differs(params.get("제조사"), record.get("manufacturer")):
        return "different_manufacturer"
    for field in ("manufacturer", "model", "model_number", *_SCOPE):
        if _differs(stored.get(field), record.get(field)):
            return f"different_{field}"
    return ""


def resolve(title, record, *, page_exists, params=None, spec=None, bound_product_id=""):
    """Return {status, basis}: same_product, conflict or unproven."""
    params, spec = params or {}, spec or {}
    if not page_exists:
        return {"status": "unproven", "basis": "page_missing"}
    contradiction = _contradiction(record, params, spec)
    if contradiction:
        return {"status": "conflict", "basis": contradiction}
    if bound_product_id and bound_product_id == record.get("product_id"):
        return {"status": "same_product", "basis": "product_record"}
    stored = spec.get("identity") or {}
    aliases = {identity_key(str(alias)) for alias in stored.get("aliases") or []}
    if stored.get("model") and identity_key(title) in aliases:
        return {"status": "same_product", "basis": "projection_alias"}
    if not _short_title(title, record):
        return {"status": "unproven", "basis": "title_not_an_abbreviation"}
    full = identity_key(full_name(record))
    if stored.get("model") and identity_key(full_name(stored)) == full:
        return {"status": "same_product", "basis": "projection_identity"}
    if identity_key(params.get("이름", "")) == full:
        return {"status": "same_product", "basis": "infobox_name"}
    return {"status": "unproven", "basis": "no_page_identity"}
