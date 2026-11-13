"""Read current wiki facts; audit Records never override a newer wiki revision."""

import json
import re
from copy import deepcopy
from types import SimpleNamespace

import mwparserfromhell

from app.core.hashing import spaced_digest
from app.products.infobox import (
    category_for_template,
    conditional_infobox_fields,
    rendered_infobox,
    research_targets,
)
from app.products.linking import current_infobox
from app.products.memory import SKU_PARAM, load_sku_rows
from app.products.memory import infobox_fields as memory_infobox_fields
from app.products.projection import CONTRACT, PARAMETER
from app.products.schema import CATEGORIES
from app.products.values import ValueProblem, canonical_text, parse, render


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
    if kind in {"dimensions", "date", "price", "warranty", "number_set"}:
        try:
            canonical_text(spec, text)
            return parse(spec, text)
        except (ValueProblem, ValueError, TypeError, KeyError):
            return None
    # Free-form composites stay raw; do not guess axes or configuration conditions.
    return None


def _recover_display(data, display, category):
    """Prove the original display with its existing hash; never infer freshness."""
    expected_hash = data.get("display_hash")
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        return None
    if "이름" not in display:
        return None
    if any(
        not isinstance(data.get(key, []), list)
        or any(not isinstance(row, dict) for row in data.get(key, []))
        for key in ("skus", "revisions", "source_conflicts")
    ):
        return None
    if spaced_digest(display) == expected_hash:
        return display.copy()
    schema = CATEGORIES[category]
    for bare in (False, True):
        try:
            fields = deepcopy(data["fields"])
            if bare:
                for fact in fields.values():
                    if isinstance(fact, dict):
                        fact.pop("condition", None)
            values = {
                key: text
                for key, fact in fields.items()
                if key in schema["fields"]
                and (text := render(schema["fields"][key], fact)) is not None
            }
            expected = rendered_infobox(category, values)
            if category == "ram":
                expected.update(memory_infobox_fields(data))
            configs = [
                {"name": c["name"], "condition": c.get("condition", ""), **c["fields"]}
                for c in data.get("configurations", [])
            ]
            expected.update(conditional_infobox_fields(category, fields, configs))
        except (ValueProblem, ValueError, KeyError, TypeError, AttributeError):
            continue
        combined = display.copy()
        for param, value in expected.items():
            if param not in display or value == display[param]:
                continue
            candidate = {**display, param: value}
            if spaced_digest(candidate) == expected_hash:
                return candidate
            combined[param] = value
        if spaced_digest(combined) == expected_hash:
            return combined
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
    displayed.add(SKU_PARAM)
    targets = research_targets(category)
    displayed.update(target["param"] for target in targets)
    shaped = (
        bool(display)
        and data.get("version") == CONTRACT["version"]
        and data.get("category") == category
        and isinstance(data.get("identity", {}), dict)
        and isinstance(data.get("fields"), dict)
        and isinstance(data.get("configurations", []), list)
        and all(
            isinstance(c, dict) and isinstance(c.get("fields"), dict) and c.get("name")
            for c in data.get("configurations", [])
        )
    )
    valid = (
        shaped
        and data.get("display_hash") == digest
        and not any(params.get(k, "").strip() and k not in keys for k in displayed)
    )
    original_display = _recover_display(data, display, category) if shaped and not valid else None
    changed = (
        {
            k
            for k in set(original_display) | displayed
            if params.get(k, "") != original_display.get(k, "")
        }
        if original_display is not None
        else set()
    )
    reusable = valid or original_display is not None
    affected = {
        path for target in targets if target["param"] in changed for path in target["record_paths"]
    }
    if category == "case" and "부피" in changed:
        affected.add("fields.volume_method")
    fields, unresolved = {}, []
    if valid:
        fields = deepcopy(data.get("fields", {}))
    else:
        if reusable:
            fields = deepcopy(data["fields"])
        for key, spec in schema["fields"].items():
            param = spec.get("param")
            if reusable and "fields." + key not in affected:
                continue
            fields.pop(key, None)
            text = params.get(param, "")
            value = _value(text, spec)
            if value is not None:
                fields[key] = value
            elif text:
                unresolved.append({"field": key, "raw_value": text})
        if reusable:
            for target in targets:
                if target["param"] in changed and params.get(target["param"]):
                    for path in target["record_paths"]:
                        key = path.removeprefix("fields.")
                        if (
                            path.startswith("fields.")
                            and schema["fields"][key].get("param") != target["param"]
                        ):
                            unresolved.append({"field": key, "raw_value": params[target["param"]]})
    for key, spec in schema["fields"].items():
        if key not in fields and params.get(spec.get("param")) == "해당 없음":
            fields[key] = {"state": "not_applicable"}
    configs = (
        [
            {
                "name": c["name"],
                "condition": c.get("condition", ""),
                **{
                    key: deepcopy(value)
                    for key, value in c.get("fields", {}).items()
                    if "configurations[]." + key not in affected
                },
            }
            for c in data.get("configurations", [])
        ]
        if reusable
        else []
    )
    if reusable:
        for key, spec in schema.get("configurations", {}).items():
            param = spec.get("param")
            if param in changed and params.get(param):
                unresolved.append({"field": "configurations[]." + key, "raw_value": params[param]})
    wiki_skus = load_sku_rows(params.get(SKU_PARAM))
    if reusable and SKU_PARAM not in changed:
        skus = deepcopy(data.get("skus", wiki_skus or []))
    elif wiki_skus is None:
        # A malformed value is kept raw instead of becoming record.skus.
        unresolved.append({"field": "skus", "raw_value": params[SKU_PARAM]})
        skus = []
    else:
        skus = wiki_skus
    if reusable and affected and SKU_PARAM not in changed:
        for sku in skus:
            for path in affected:
                if path.startswith("skus[]."):
                    sku.pop(path.removeprefix("skus[]."), None)
        for target in targets:
            if target["param"] in changed and params.get(target["param"]):
                for path in target["record_paths"]:
                    if path.startswith("skus[]."):
                        unresolved.append({"field": path, "raw_value": params[target["param"]]})
    record = {
        "variant": None,
        "hardware_revision": None,
        "model_number": None,
        "aliases": [],
        **(deepcopy(data.get("identity", {})) if reusable else {}),
        **identity,
        "fields": fields,
        "configurations": configs,
        "skus": skus,
        "sources": deepcopy(data.get("sources", [])),
        "revisions": deepcopy(data.get("revisions", [])) if reusable else [],
        "source_conflicts": deepcopy(data.get("source_conflicts", [])) if reusable else [],
    }
    return {
        "record": record,
        "wiki_revision_id": snapshot.revision_id,
        "infobox_fields": params,
        "unresolved_fields": unresolved,
        "projection_valid": valid,
        "projection_reconciled": original_display is not None,
        "changed_infobox_fields": sorted(changed),
        "unreconciled_projection": deepcopy(data) if data and not reusable else None,
        "source_of_truth": "mediawiki",
    }


def embedded_product_id(wikitext):
    """Read one verified product projection without binding a frozen Record."""
    categories = [
        category
        for node in mwparserfromhell.parse(wikitext).filter_templates(recursive=False)
        if (category := category_for_template(str(node.name)))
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
