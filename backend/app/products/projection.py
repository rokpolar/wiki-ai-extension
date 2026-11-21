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


def display_hash(display):
    """The hash written as display_hash in the projection; same bytes as spaced_digest."""
    return spaced_digest(display)


def _identity(identity: dict) -> dict:
    """Identity keys in IDENTITY order, then any others sorted, whatever order the caller used."""
    from app.products.schema import IDENTITY

    keys = [k for k in IDENTITY if k in identity] + sorted(k for k in identity if k not in IDENTITY)
    return {key: deepcopy(identity[key]) for key in keys}


_REVISION_KEYS = ("name", "hardware_revision", "fields", "configurations")


def _canonical(value):
    """A copy with every object's keys sorted; list order is meaning and stays."""
    if isinstance(value, dict):
        return {key: _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return deepcopy(value)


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
    displays=None,
) -> str:
    """Keep unit, axes, currency, conditions and each configuration together.

    Call only with validated facts. JSON escapes `<` so a source string cannot
    close the nowiki wrapper or inject template syntax.

    The top-level display fields and hash always describe the first infobox, which carries
    this parameter, and `fields` the facts common to every revision. A page with one
    infobox per hardware revision also passes `displays`, (hardware revision, displayed
    values) in page order, first infobox included, and each is bound as `infoboxes`.
    """

    from app.products.schema import CATEGORIES

    # A page with one infobox per revision writes every object with its keys sorted, so the
    # order a record was written in never changes the bytes, and keeps a stated 해당 없음 its
    # infoboxes show; one infobox stays as it was.
    fact = _canonical if displays else deepcopy

    def facts(values, section):
        """Schema order, then any other keys sorted, so input order never changes the bytes."""
        known = list(CATEGORIES[category].get(section, {}))
        keys = [k for k in known if k in values] + sorted(k for k in values if k not in known)
        return {
            key: fact(values[key])
            for key in keys
            if isinstance(values[key], dict) and (displays or not values[key].get("state"))
        }

    def ordered(values, section):
        known = list(CATEGORIES[category].get(section, {}))
        keys = [k for k in known if k in values] + sorted(k for k in values if k not in known)
        return {key: _canonical(values[key]) for key in keys}

    def revision(value):
        """One revision in a fixed key order, its facts in schema order."""
        if not isinstance(value, dict):
            return deepcopy(value)
        out = {}
        for key in [k for k in _REVISION_KEYS if k in value] + sorted(
            k for k in value if k not in _REVISION_KEYS
        ):
            item = value[key]
            if key == "fields" and isinstance(item, dict):
                item = ordered(item, "fields")
            elif key == "configurations" and isinstance(item, list):
                item = [
                    {
                        **{k: c[k] for k in ("name", "condition") if k in c},
                        **ordered(
                            {k: v for k, v in c.items() if k not in {"name", "condition"}},
                            "configurations",
                        ),
                    }
                    if isinstance(c, dict)
                    else deepcopy(c)
                    for c in item
                ]
            else:
                item = deepcopy(item)
            out[key] = item
        return out

    # A page with one infobox per revision writes each revision canonically; older revision
    # records stay as written, so an unrelated edit does not rewrite them.
    revisions = [revision(r) for r in revisions or []] if displays else revisions
    data = {
        "version": CONTRACT["version"],
        "document_status": document_status,
        "display_fields": sorted(display),
        "display_hash": display_hash(display),
        "category": category,
        "identity": _identity(identity or {}),
        "sources": fact(sources or []),
        "skus": fact(skus or []),
        "revisions": deepcopy(revisions or []),
        "fields": facts(fields, "fields"),
        "configurations": [
            {
                "name": c["name"],
                "condition": c.get("condition", ""),
                "fields": facts(c, "configurations"),
            }
            for c in configurations
        ],
    }
    if displays:
        data["infoboxes"] = [
            {
                "hardware_revision": hardware_revision,
                "display_fields": sorted(shown),
                "display_hash": display_hash(shown),
            }
            for hardware_revision, shown in displays
        ]
    if source_conflicts:
        data["source_conflicts"] = fact(source_conflicts)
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
