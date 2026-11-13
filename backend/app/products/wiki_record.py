"""Read current wiki facts; audit Records never override a newer wiki revision."""

import json
import re
from copy import deepcopy
from types import SimpleNamespace

import mwparserfromhell

from app.core.hashing import spaced_digest
from app.products.infobox import category_for_template
from app.products.linking import current_infobox
from app.products.projection import CONTRACT, PARAMETER
from app.products.schema import CATEGORIES


def _json(value, default):
    try:
        return json.loads(re.sub(r"</?nowiki>", "", value or "", flags=re.I))
    except (ValueError, TypeError):
        return default


def _value(text, spec):
    kind, unit = spec["kind"], spec.get("unit", "")
    if not text.strip():
        return None
    if text == "해당 없음":
        return {"state": "not_applicable"}
    if kind == "text":
        return {"value": text}
    if kind in {"quantity", "integer"}:
        m = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*" + re.escape(unit) + r"\s*", text)
        if m and (kind != "integer" or "." not in m[1]):
            return {
                "value": int(m[1]) if "." not in m[1] else float(m[1]),
                **({"unit": unit} if unit else {}),
            }
    if kind == "bool" and text in {"예", "아니요"}:
        return {"value": text == "예"}
    if kind == "enum":
        for value in spec["choices"]:
            if text == spec.get("labels", {}).get(value, value):
                return {"value": value}
    # Composite values require explicit source/condition review; no prose-number guessing.
    return None


def read(snapshot, identity):
    category = identity["category"]
    schema = CATEGORIES[category]
    params = current_infobox(snapshot.wikitext, schema["template"])
    data = _json(params.get(PARAMETER), {})
    if not isinstance(data, dict):
        data = {}
    keys = data.get("display_fields", [])
    display = (
        {k: params.get(k, "") for k in keys}
        if isinstance(keys, list)
        and all(isinstance(k, str) for k in keys)
        and len(keys) == len(set(keys))
        and PARAMETER not in keys
        else {}
    )
    digest = spaced_digest(display)
    displayed = {
        s["param"].split(".", 1)[0]
        for section in ("fields", "configurations")
        for s in schema.get(section, {}).values()
        if s.get("param") and not s["param"].startswith("@")
    }
    valid = (
        bool(display)
        and data.get("version") == CONTRACT["version"]
        and data.get("display_hash") == digest
        and data.get("category") == category
        and isinstance(data.get("identity", {}), dict)
        and isinstance(data.get("fields"), dict)
        and isinstance(data.get("configurations", []), list)
        and all(
            isinstance(c, dict) and isinstance(c.get("fields"), dict) and c.get("name")
            for c in data.get("configurations", [])
        )
        and not any(params.get(k, "").strip() and k not in keys for k in displayed)
    )
    fields, unresolved = {}, []
    if valid:
        fields = deepcopy(data.get("fields", {}))
        for key, spec in schema["fields"].items():
            if key not in fields and params.get(spec.get("param")) == "해당 없음":
                fields[key] = {"state": "not_applicable"}
    else:
        for key, spec in schema["fields"].items():
            text = params.get(spec.get("param"), "")
            value = _value(text, spec)
            if value is not None:
                fields[key] = value
            elif text:
                unresolved.append({"field": key, "raw_value": text})
    configs = (
        [
            {
                "name": c["name"],
                "condition": c.get("condition", ""),
                **deepcopy(c.get("fields", {})),
            }
            for c in data.get("configurations", [])
        ]
        if valid
        else []
    )
    record = {
        "variant": None,
        "hardware_revision": None,
        "model_number": None,
        "aliases": [],
        **(deepcopy(data.get("identity", {})) if valid else {}),
        **identity,
        "fields": fields,
        "configurations": configs,
        "skus": deepcopy(data.get("skus", _json(params.get("SKU 사양"), [])))
        if valid
        else _json(params.get("SKU 사양"), []),
        "sources": deepcopy(data.get("sources", [])),
        "revisions": deepcopy(data.get("revisions", [])) if valid else [],
        "source_conflicts": deepcopy(data.get("source_conflicts", [])) if valid else [],
    }
    return {
        "record": record,
        "wiki_revision_id": snapshot.revision_id,
        "infobox_fields": params,
        "unresolved_fields": unresolved,
        "projection_valid": valid,
        "source_of_truth": "mediawiki",
    }


def embedded_product_id(wikitext):
    """Read one verified product projection without binding a frozen Record."""
    categories = [
        category
        for node in mwparserfromhell.parse(wikitext).filter_templates(recursive=False)
        if (category := category_for_template(str(node.name).strip().split(":")[-1]))
    ]
    if len(categories) != 1:
        return None
    observed = read(
        SimpleNamespace(wikitext=wikitext, revision_id=None), {"category": categories[0]}
    )
    product_id = observed["record"].get("product_id")
    return (
        product_id
        if observed["projection_valid"] and isinstance(product_id, str) and product_id.strip()
        else None
    )
