"""Versioned typed facts alongside human-readable infobox values."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path

from app.core.hashing import spaced_digest

CONTRACT = json.loads(Path(__file__).with_name("product_projection.json").read_text())
PARAMETER = CONTRACT["parameter"]
_NOWIKI = re.compile(r"</?nowiki>", re.I)


def load_projection(raw, default=None):
    """Read the JSON stored in the projection parameter (nowiki tags removed). Invalid JSON
    returns default; callers check the type they need.
    """
    try:
        return json.loads(_NOWIKI.sub("", raw or ""))
    except (ValueError, TypeError):
        return default


def _projected_spec(key: str, spec: dict) -> dict:
    out = {"kind": spec["kind"]}
    if "axes" in spec:
        out["axes"] = list(spec["axes"])
    if "unit" in spec:
        out["unit"] = spec["unit"]
    if spec["kind"] == "enum":
        out["labels"] = dict(spec["labels"])
    param = spec.get("projection_param", spec.get("param"))
    if param is None and "label" in spec:
        param = "@" + key
    out["param"] = param
    for name in ("label", "price_kind"):
        if name in spec:
            out[name] = spec[name]
    return out


def contract_categories() -> dict:
    """The categories section of product_projection.json, derived from schema.CATEGORIES.

    A fact with no infobox row is published as "@<field>" under its filter label.
    """
    from app.products.schema import CATEGORIES

    return {
        category: {
            "template": schema["template"],
            **{
                section: {
                    key: _projected_spec(key, spec) for key, spec in schema.get(section, {}).items()
                }
                for section in ("fields", "configurations")
            },
        }
        for category, schema in CATEGORIES.items()
    }


def display_hash(display):
    """The hash written as display_hash in the projection; same bytes as spaced_digest."""
    return spaced_digest(display)


def infobox_projection(
    category: str,
    fields: dict,
    configurations: list[dict],
    display: dict,
    document_status="production",
    sources=None,
    skus=None,
    revisions=None,
    identity=None,
    source_conflicts=None,
) -> str:
    """Keep unit, axes, currency, conditions and each configuration together.

    Call only with validated facts. JSON escapes `<` so a source string cannot
    close the nowiki wrapper or inject template syntax.
    """

    def facts(values):
        return {
            key: deepcopy(value)
            for key, value in values.items()
            if isinstance(value, dict) and not value.get("state")
        }

    data = {
        "version": CONTRACT["version"],
        "document_status": document_status,
        "display_fields": sorted(display),
        "display_hash": display_hash(display),
        "category": category,
        "identity": deepcopy(identity or {}),
        "sources": deepcopy(sources or []),
        "skus": deepcopy(skus or []),
        "revisions": deepcopy(revisions or []),
        "fields": facts(fields),
        "configurations": [
            {"name": c["name"], "condition": c.get("condition", ""), "fields": facts(c)}
            for c in configurations
        ],
    }
    if source_conflicts:
        data["source_conflicts"] = deepcopy(source_conflicts)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("|", "\\u007c")
    return "<nowiki>" + text + "</nowiki>"


def public_product_document(title, wikitext="", status=None, *, namespace=0):
    if namespace != 0:
        return False
    if "후기" in str(title).replace("_", " ").split("/")[1:]:
        return False
    prefix = str(title).replace("_", " ").split(":", 1)
    if len(prefix) == 2 and prefix[0].strip().casefold() in {
        name.casefold() for name in CONTRACT["document_policy"]["non_product_namespaces"]
    }:
        return False
    statuses = set(CONTRACT["document_policy"]["test_statuses"])
    if str(status or "").strip().casefold() in statuses:
        return False
    text = str(wikitext or "")
    if "<!-- sffwiki:filter-test -->" in text.casefold():
        return False
    import mwparserfromhell

    # Inspect the first product infobox, including an alias inside a wrapper.
    # Nested/body examples must not change the status of that infobox.
    templates = mwparserfromhell.parse(text).filter_templates(recursive=True)
    names = {spec["template"].casefold() for spec in CONTRACT["categories"].values()}
    boxes = [
        template
        for template in templates
        if str(template.name).strip().replace("_", " ").split(":")[-1].strip().casefold() in names
        or any(str(p.name).strip() in {"이름", "제품명"} for p in template.params)
    ]
    if not boxes:
        # An unknown redirect may expose only the reserved status parameters.
        boxes = [
            template
            for template in templates
            if any(
                str(p.name).strip().casefold()
                in {"문서 상태", "document_status", "테스트 문서", "filter_test"}
                for p in template.params
            )
        ]
    for template in boxes[:1]:
        for parameter in template.params:
            key = str(parameter.name).strip().casefold()
            value = str(parameter.value).strip().casefold()
            if key in {"문서 상태", "document_status"} and value in statuses:
                return False
            if key in {"테스트 문서", "filter_test"} and value in {
                "1",
                "true",
                "yes",
                "예",
            }:
                return False
    return True
