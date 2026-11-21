"""Read current wiki facts; audit Records never override a newer wiki revision."""

import re
from copy import deepcopy
from dataclasses import dataclass
from functools import cache
from types import SimpleNamespace

import mwparserfromhell

from app.products.infobox import (
    conditional_infobox_fields,
    rendered_infobox,
    research_targets,
)
from app.products.memory import SKU_PARAM, load_sku_rows
from app.products.memory import infobox_fields as memory_infobox_fields
from app.products.normalize import canonical_product_id, identity_key
from app.products.page_identity import strip_maker
from app.products.projection import CONTRACT, PARAMETER, display_hash, load_projection
from app.products.record import normalize_record
from app.products.revision_boxes import (
    Box,
    BoxKind,
    PageBoxes,
    common_view,
    label_hardware_revision,
    merge_skus,
    page_boxes,
    revision_id,
    revision_key,
    revision_skus,
    revision_views,
    scoped_source_ids,
    split_common,
    stored_hardware_revision,
)
from app.products.schema import CATEGORIES
from app.products.values import ValueProblem, canonical_text, parse, render
from app.wikitext.infobox import infobox_params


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
    if display_hash(display) == expected_hash:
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
            if display_hash(candidate) == expected_hash:
                return candidate
            combined[param] = value
        if display_hash(combined) == expected_hash:
            return combined
    return None


def _display(params, data):
    """The visible values the projection claims it was rendered from."""
    keys = data.get("display_fields", [])
    display = (
        {k: params.get(k, "") for k in keys}
        if isinstance(keys, list)
        and all(isinstance(k, str) for k in keys)
        and len(keys) == len(set(keys))
        and PARAMETER not in keys
        else {}
    )
    return keys, display


@cache
def _displayed_params(category):
    """Every infobox parameter that carries structured data for this category."""
    schema = CATEGORIES[category]
    displayed = {
        s["param"].split(".", 1)[0]
        for section in ("fields", "configurations")
        for s in schema.get(section, {}).values()
        if s.get("param") and not s["param"].startswith("@")
    }
    displayed.add(SKU_PARAM)
    displayed.update(target["param"] for target in research_targets(category))
    return frozenset(displayed)


def _shaped(data, category, display):
    return (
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


# A changed case volume also invalidates how the volume was measured.
_EXTRA_AFFECTED = {("case", "부피"): ("fields.volume_method",)}


def _affected_paths(category, targets, changed):
    affected = {
        path for target in targets if target["param"] in changed for path in target["record_paths"]
    }
    for (owner, param), paths in _EXTRA_AFFECTED.items():
        if category == owner and param in changed:
            affected.update(paths)
    return affected


def _changed_targets(targets, changed, params):
    """Research targets whose visible parameter changed and still holds a value."""
    return [t for t in targets if t["param"] in changed and params.get(t["param"])]


def _read_fields(schema, params, data, valid, reusable, affected, changed_targets, unresolved):
    if valid:
        fields = deepcopy(data.get("fields", {}))
    else:
        fields = deepcopy(data["fields"]) if reusable else {}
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
            for target in changed_targets:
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
    return fields


def _read_configurations(schema, params, data, reusable, affected, changed, unresolved):
    if not reusable:
        return []
    configs = [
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
    for key, spec in schema.get("configurations", {}).items():
        param = spec.get("param")
        if param in changed and params.get(param):
            unresolved.append({"field": "configurations[]." + key, "raw_value": params[param]})
    return configs


def _read_skus(params, data, reusable, affected, changed, changed_targets, unresolved):
    wiki_skus = load_sku_rows(params.get(SKU_PARAM))
    if reusable and SKU_PARAM not in changed:
        skus = deepcopy(data.get("skus", wiki_skus or []))
    elif wiki_skus is None:
        # A malformed value is kept raw instead of becoming record.skus.
        unresolved.append({"field": "skus", "raw_value": params[SKU_PARAM]})
        return []
    else:
        return wiki_skus
    if reusable and affected and SKU_PARAM not in changed:
        for sku in skus:
            for path in affected:
                if path.startswith("skus[]."):
                    sku.pop(path.removeprefix("skus[]."), None)
        for target in changed_targets:
            for path in target["record_paths"]:
                if path.startswith("skus[]."):
                    unresolved.append({"field": path, "raw_value": params[target["param"]]})
    return skus


def _readable(text):
    """What a reader of a row sees: its text without references, markup or line breaks, or
    None when stripping markup would lose part of it (a template or a parameter).
    """
    code = mwparserfromhell.parse(text or "")
    for tag in reversed(code.filter_tags()):
        name = str(tag.tag).strip().casefold()
        if name == "ref":
            code.remove(tag)
        elif name == "br":
            code.replace(tag, "; ")
    for template in code.filter_templates(recursive=False):
        if str(template.name).strip() == "!":
            code.replace(template, "|")
    if code.filter_templates() or code.filter_arguments():
        return None
    return " ".join(code.strip_code().split())


def _stored_record(data, category, identity):
    """The record a revision page's projection stores, in record form, or None when the
    projection is not shaped like one.
    """

    def config(c, nested):
        return (
            isinstance(c, dict)
            and isinstance(c.get("name"), str)
            and c["name"]
            and isinstance(c.get("condition", ""), str)
            and (isinstance(c.get("fields"), dict) if nested else True)
        )

    revisions, entries = data.get("revisions"), data.get("infoboxes")
    if not (
        data.get("version") == CONTRACT["version"]
        and data.get("category") == category
        and isinstance(data.get("identity", {}), dict)
        and isinstance(data.get("fields"), dict)
        and isinstance(data.get("configurations", []), list)
        and all(config(c, True) for c in data.get("configurations", []))
        and isinstance(revisions, list)
        and isinstance(entries, list)
        and revisions
        and len(revisions) == len(entries)
        and all(isinstance(e, dict) for e in entries)
        and all(
            isinstance(r, dict)
            and isinstance(r.get("name"), str)
            and isinstance(r.get("configurations", []), list)
            and all(config(c, False) for c in r.get("configurations", []))
            for r in revisions
        )
        # The top level, which a reader of the first infobox alone trusts, is the first's.
        and data.get("display_hash") == entries[0].get("display_hash")
        and data.get("display_fields") == entries[0].get("display_fields")
        and all(
            e.get("hardware_revision") == stored_hardware_revision(r)
            for r, e in zip(revisions, entries, strict=True)
        )
    ):
        return None
    return {
        **deepcopy(data.get("identity", {})),
        **identity,
        "fields": deepcopy(data["fields"]),
        "configurations": [
            {"name": c["name"], "condition": c.get("condition", ""), **deepcopy(c["fields"])}
            for c in data.get("configurations", [])
        ],
        "skus": deepcopy(data.get("skus", [])),
        "sources": deepcopy(data.get("sources", [])),
        "revisions": deepcopy(revisions),
        "source_conflicts": deepcopy(data.get("source_conflicts", [])),
        "document_status": data.get("document_status", "production"),
    }


@dataclass
class _RevisionRead:
    """What one infobox of a revision page states, read against the infobox its revision of
    the stored record generates. `generated` is None when nothing stored describes it.
    """

    box: Box
    hardware_revision: str
    valid: bool
    changed: set
    fields: dict
    configs: list
    skus: list
    unresolved: list


def _read_revision_box(category, box, hardware_revision, stored, generated, entry):
    """One infobox's facts. A row that says what the stored revision's infobox would say keeps
    the stored facts behind it; any other row is read from its text, and a fact whose row is
    gone is gone. A stored fact no row can show keeps its place.
    """
    schema = CATEGORIES[category]
    targets = research_targets(category)
    params = box.params
    displayed = _displayed_params(category) - {SKU_PARAM}
    unresolved: list[dict] = []
    if generated is None:
        changed = set()
        read_params = set(params)
        fields, configs, skus = {}, [], []
    else:
        own = next(
            r
            for r in stored["revisions"]
            if revision_key(stored_hardware_revision(r)) == revision_key(hardware_revision)
        )
        view = {"fields." + key for key in {**stored["fields"], **own.get("fields", {})}} | {
            "configurations[]." + key
            for config in [*stored["configurations"], *own.get("configurations", [])]
            for key in config
        }

        def differs(param):
            # A row the stored facts would show and the infobox leaves out was cleared; one
            # the infobox leaves out that no stored fact backs (용량 the SKUs imply) was not.
            if _readable(params.get(param)) == _readable(generated.get(param)):
                return False
            return bool(params.get(param)) or bool(
                _affected_paths(category, targets, {param}) & view
            )

        changed = {p for p in displayed if differs(p)}
        if load_sku_rows(params.get(SKU_PARAM)) != load_sku_rows(generated.get(SKU_PARAM)):
            changed.add(SKU_PARAM)
        read_params = changed
        affected = _affected_paths(category, targets, changed)
        fields = {
            key: deepcopy(fact)
            for key, fact in {**stored["fields"], **own.get("fields", {})}.items()
            if "fields." + key not in affected
        }
        configs = []
        for config in [*stored["configurations"], *own.get("configurations", [])]:
            kept = {
                key: deepcopy(value)
                for key, value in config.items()
                if key in {"name", "condition"} or "configurations[]." + key not in affected
            }
            if set(kept) - {"name", "condition"}:
                configs.append(kept)
        skus = deepcopy(revision_skus(stored["skus"], hardware_revision))
    for key, spec in schema["fields"].items():
        param = spec.get("param")
        if param not in read_params or not params.get(param):
            continue
        plain = _readable(params[param])
        value = _value(plain, spec) if plain is not None else None
        if value is not None:
            fields[key] = value
        else:
            unresolved.append({"field": key, "raw_value": params[param]})
    for target in targets:
        param = target["param"]
        if param in read_params and params.get(param):
            # A row of several facts, or of configurations, is not read from its text.
            unresolved.extend(
                {"field": path.removeprefix("fields."), "raw_value": params[param]}
                for path in target["record_paths"]
                if not path.startswith("fields.")
                or schema["fields"][path.removeprefix("fields.")].get("param") != param
            )
    if SKU_PARAM in read_params and params.get(SKU_PARAM):
        rows = load_sku_rows(params[SKU_PARAM])
        if rows is None:
            unresolved.append({"field": "skus", "raw_value": params[SKU_PARAM]})
            rows = []
        key = revision_key(hardware_revision)
        # A row naming another revision is not this infobox's to state.
        if any(revision_key(row.get("hardware_revision") or "") not in {"", key} for row in rows):
            unresolved.append({"field": "skus", "raw_value": params[SKU_PARAM]})
        skus = [r for r in rows if revision_key(r.get("hardware_revision") or "") in {"", key}]
    elif SKU_PARAM in read_params:
        skus = []
    keys, display = _display(params, entry or {})
    valid = bool(
        generated is not None
        and not changed
        and display
        and entry.get("display_hash") == display_hash(display)
        and not any(params.get(k, "").strip() and k not in keys for k in displayed)
    )
    return _RevisionRead(box, hardware_revision, valid, changed, fields, configs, skus, unresolved)


def _read_revisions(page, identity):
    """A page with one infobox per hardware revision. Every row is read against what the
    stored record's infobox for its revision would show: a row that matches keeps the stored
    facts, any other row is read from its text. What every infobox then states identically is
    common and the rest belongs to the revision that states it, the rule validation uses. The
    stored record is used at all only when it passes the record's own rules and names every
    infobox; it is certified only when, in addition, every infobox is exactly the one it
    generates, in its order, under its display hash.
    """
    category = identity["category"]
    parsed = load_projection(page.boxes[0].params.get(PARAMETER), {})
    data = parsed if isinstance(parsed, dict) else {}
    stored = _stored_record(data, category, identity) if data else None
    # A page need not store its Product ID; the record is checked under the one it derives.
    normalized = (
        normalize_record(
            {
                **stored,
                "product_id": stored.get("product_id")
                or canonical_product_id(
                    category, stored.get("manufacturer") or "", stored.get("model") or ""
                ),
            },
            revision_infoboxes=True,
        )
        if stored
        else None
    )
    by_key = {}
    if normalized and normalized["ok"] and not normalized["unsupported_fields"]:
        by_key = {
            revision_key(r["name"]): (r, entry, box)
            for r, entry, box in zip(
                stored["revisions"], data["infoboxes"], normalized["infoboxes"], strict=True
            )
        }
    reusable = bool(by_key) and all(
        box.key in by_key and _unique_names(box.node) for box in page.boxes
    )
    reads = []
    for box in page.boxes:
        bound = by_key.get(box.key) if reusable else None
        hardware_revision = (
            stored_hardware_revision(bound[0]) if bound else label_hardware_revision(box.label)
        )
        reads.append(
            _read_revision_box(
                category,
                box,
                hardware_revision,
                stored,
                bound[2] if bound else None,
                bound[1] if bound else None,
            )
        )
    valid = (
        reusable and [box.key for box in page.boxes] == list(by_key) and all(r.valid for r in reads)
    )
    if valid:
        return reads, stored, data, True, True
    scoped = scoped_source_ids(data.get("sources"))
    common_fields, own_fields = split_common([r.fields for r in reads], scoped)
    common_configs, own_configs = split_common(
        [{(c["name"], c.get("condition", "")): c for c in r.configs} for r in reads], scoped
    )
    revisions = [
        {
            "name": r.box.label,
            "hardware_revision": r.hardware_revision,
            "fields": fields,
            "configurations": list(configs.values()),
        }
        for r, fields, configs in zip(reads, own_fields, own_configs, strict=True)
    ]
    record = {
        **(stored or {}),
        **identity,
        "fields": common_fields,
        "configurations": list(common_configs.values()),
        "skus": merge_skus([r.skus for r in reads], [r.hardware_revision for r in reads]),
        "revisions": revisions,
    }
    return reads, record, data, False, reusable


def _unique_names(node):
    names = [str(p.name).strip() for p in node.params]
    return len(names) == len(set(names))


def _product_id(record, page):
    """The Product ID a page's revisions are named under: the one it stores, else the one its
    identity derives, else the one its infobox's 제조사 and 이름 derive.
    """
    category, maker = record["category"], record.get("manufacturer") or ""
    if record.get("product_id"):
        return record["product_id"]
    if maker and record.get("model"):
        return canonical_product_id(category, maker, record["model"])
    params = page.first.params
    maker = params.get("제조사") or maker
    name = strip_maker(identity_key(params.get("이름", "")), maker)
    return canonical_product_id(category, maker, name) if maker and name else None


def read(snapshot, identity):
    category = identity["category"]
    page = page_boxes(snapshot.wikitext)
    if page.kind in {BoxKind.SINGLE, BoxKind.REVISIONS} and page.category != category:
        page = PageBoxes(BoxKind.NONE)
    first = page.first
    params = first.filled() if first else {}
    if page.kind is BoxKind.INVALID:
        # No infobox speaks for the product, so nothing the page stores is reused.
        parsed = load_projection(params.get(PARAMETER), {})
        data = parsed if isinstance(parsed, dict) else {}
        fields, configs, skus, revisions, unresolved = {}, [], [], [], []
        valid = reusable = reconciled = False
        changed = set()
    elif page.kind is BoxKind.REVISIONS:
        reads, built, data, valid, reusable = _read_revisions(page, identity)
        fields, configs, skus = built["fields"], built["configurations"], built["skus"]
        revisions = built["revisions"]
        reconciled = reusable and not valid
        changed = set().union(*(r.changed for r in reads))
        unresolved = [{**item, "revision": r.box.label} for r in reads for item in r.unresolved]
    else:
        # One infobox is found as it always was: by the category's own template name.
        params = infobox_params(snapshot.wikitext, CATEGORIES[category]["template"])
        parsed = load_projection(params.get(PARAMETER), {})
        data = parsed if isinstance(parsed, dict) else {}
        schema = CATEGORIES[category]
        keys, display = _display(params, data)
        displayed = _displayed_params(category)
        targets = research_targets(category)
        shaped = _shaped(data, category, display)
        valid = bool(
            shaped
            and data.get("display_hash") == display_hash(display)
            and not any(params.get(k, "").strip() and k not in keys for k in displayed)
        )
        original_display = (
            _recover_display(data, display, category) if shaped and not valid else None
        )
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
        reconciled = original_display is not None
        affected = _affected_paths(category, targets, changed)
        changed_targets = _changed_targets(targets, changed, params)
        unresolved = []
        fields = _read_fields(
            schema, params, data, valid, reusable, affected, changed_targets, unresolved
        )
        configs = _read_configurations(
            schema, params, data, reusable, affected, changed, unresolved
        )
        skus = _read_skus(params, data, reusable, affected, changed, changed_targets, unresolved)
        revisions = deepcopy(data.get("revisions", [])) if reusable else []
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
        "sources": deepcopy(data.get("sources", [])) if page.kind is not BoxKind.INVALID else [],
        "revisions": revisions,
        "source_conflicts": deepcopy(data.get("source_conflicts", [])) if reusable else [],
    }
    result = {
        "record": record,
        "wiki_revision_id": snapshot.revision_id,
        "infobox_fields": params,
        "unresolved_fields": unresolved,
        "projection_valid": valid,
        "projection_reconciled": reconciled,
        "changed_infobox_fields": sorted(changed),
        "unreconciled_projection": deepcopy(data) if data and not reusable else None,
        "source_of_truth": "mediawiki",
    }
    if page.kind is BoxKind.REVISIONS:
        product_id = _product_id(record, page)
        named = {**record, "product_id": product_id}
        result["infoboxes"] = [
            {
                "revision_id": revision_id(product_id, r.hardware_revision) if product_id else None,
                "name": r.box.label,
                "hardware_revision": r.hardware_revision,
                "infobox_fields": r.box.params,
                "display_valid": r.valid,
            }
            for r in reads
        ]
        result["revision_views"] = revision_views(named)
        result["common_view"] = common_view(named)
    elif page.kind is BoxKind.INVALID:
        result["infobox_problems"] = [problem.value for problem in page.problems]
    return result


def embedded_product_id(wikitext):
    """Read one verified product projection without binding a frozen Record. A page with one
    infobox per hardware revision has one Product ID, like a page with one infobox.
    """
    page = page_boxes(wikitext)
    if page.kind not in {BoxKind.SINGLE, BoxKind.REVISIONS}:
        return None
    observed = read(
        SimpleNamespace(wikitext=wikitext, revision_id=None), {"category": page.category}
    )
    product_id = observed["record"].get("product_id")
    return (
        product_id
        if observed["projection_valid"] and isinstance(product_id, str) and product_id.strip()
        else None
    )
