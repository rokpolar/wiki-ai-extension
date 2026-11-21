"""Read current wiki facts; audit Records never override a newer wiki revision."""

import re
from copy import deepcopy
from dataclasses import dataclass
from functools import cache
from types import SimpleNamespace

from app.products.infobox import (
    conditional_infobox_fields,
    rendered_infobox,
    research_targets,
)
from app.products.memory import SKU_PARAM, load_sku_rows
from app.products.memory import infobox_fields as memory_infobox_fields
from app.products.normalize import canonical_product_id
from app.products.projection import CONTRACT, PARAMETER, display_hash, load_projection
from app.products.revision_boxes import (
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
from app.products.values import ValueProblem, canonical_text, facts_equal, parse, render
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


def _read_configurations(
    schema, params, data, reusable, affected, changed, unresolved, *, rows=False
):
    if not reusable:
        # Configuration rows are not read from text. With `rows` they are reported, not dropped.
        for key, spec in schema.get("configurations", {}).items() if rows else ():
            if params.get(spec.get("param")):
                unresolved.append(
                    {"field": "configurations[]." + key, "raw_value": params[spec["param"]]}
                )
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


@dataclass
class _BoxRead:
    """What one infobox says, read against the projection that describes it."""

    params: dict
    data: dict
    valid: bool
    reconciled: bool
    changed: set
    fields: dict
    configs: list
    skus: list
    unresolved: list

    @property
    def reusable(self) -> bool:
        return self.valid or self.reconciled


def _contradicted(schema, params, fields) -> set[str]:
    """Visible rows whose text states something other than the stored fact they show."""
    found = set()
    for key, spec in schema["fields"].items():
        param, fact = spec.get("param"), fields.get(key)
        text = params.get(param, "") if param else ""
        if not text or not isinstance(fact, dict):
            continue
        parsed = _value(text, spec)
        if parsed is not None and not facts_equal(
            {k: v for k, v in fact.items() if k in parsed}, parsed
        ):
            found.add(param)
    return found


def _read_box(category, params, data, *, rows=False) -> _BoxRead:
    """Read one infobox's facts. A fact the projection still vouches for comes from the
    projection; one whose visible row changed is read again from the row. With `rows`, a row
    whose text contradicts the stored fact counts as changed even when the hash matches, and
    configuration rows that cannot be read are reported.
    """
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
    reconciled = original_display is not None

    def facts(valid, reusable, changed):
        affected = _affected_paths(category, targets, changed)
        changed_targets = _changed_targets(targets, changed, params)
        unresolved: list[dict] = []
        fields = _read_fields(
            schema, params, data, valid, reusable, affected, changed_targets, unresolved
        )
        configs = _read_configurations(
            schema, params, data, reusable, affected, changed, unresolved, rows=rows
        )
        skus = _read_skus(params, data, reusable, affected, changed, changed_targets, unresolved)
        return fields, configs, skus, unresolved

    fields, configs, skus, unresolved = facts(valid, valid or reconciled, changed)
    if rows and (valid or reconciled) and (contradicted := _contradicted(schema, params, fields)):
        valid, reconciled, changed = False, True, changed | contradicted
        fields, configs, skus, unresolved = facts(False, True, changed)
    return _BoxRead(params, data, valid, reconciled, changed, fields, configs, skus, unresolved)


def _nested(configurations) -> list[dict]:
    """A revision's configurations, written the way the projection writes common ones."""
    return [
        {
            "name": c["name"],
            "condition": c.get("condition", ""),
            "fields": {k: v for k, v in c.items() if k not in {"name", "condition"}},
        }
        for c in configurations or []
        if isinstance(c, dict) and c.get("name")
    ]


def _bound_views(page, data):
    """For each infobox of a revision page, the projection as that infobox's own: the common
    facts plus its revision's, with its own display hash and SKUs. None for an infobox the
    projection does not bind: the revision at its place must carry its `버전`, and the top
    level, which a reader of the first infobox alone trusts, must describe the first.
    """
    revisions, entries = data.get("revisions"), data.get("infoboxes")
    if not (
        isinstance(revisions, list)
        and isinstance(entries, list)
        and len(revisions) == len(entries)
        and entries
        and isinstance(entries[0], dict)
        and data.get("display_hash") == entries[0].get("display_hash")
        and data.get("display_fields") == entries[0].get("display_fields")
        and isinstance(data.get("fields"), dict)
        and isinstance(data.get("configurations"), list)
    ):
        return [None for _ in page.boxes]
    views = []
    for position, box in enumerate(page.boxes):
        revision = revisions[position] if position < len(revisions) else None
        entry = entries[position] if position < len(entries) else None
        if not (
            isinstance(revision, dict)
            and isinstance(entry, dict)
            and isinstance(revision.get("name"), str)
            and revision_key(revision["name"]) == box.key
            and entry.get("hardware_revision") == stored_hardware_revision(revision)
            and isinstance(revision.get("fields", {}), dict)
            and isinstance(revision.get("configurations", []), list)
        ):
            views.append(None)
            continue
        views.append(
            {
                **data,
                "fields": {**data["fields"], **revision.get("fields", {})},
                "configurations": [
                    *data["configurations"],
                    *_nested(revision.get("configurations")),
                ],
                "skus": revision_skus(data.get("skus"), stored_hardware_revision(revision)),
                "display_fields": entry.get("display_fields"),
                "display_hash": entry.get("display_hash"),
                "revisions": [],
            }
        )
    return views


def _scope_key(config):
    return (config["name"], config.get("condition", ""))


def _shown(category, params) -> set[str]:
    """The record paths an infobox's visible rows state."""
    return _affected_paths(category, research_targets(category), set(params))


def _hidden_configs(configurations, shown) -> dict:
    """The stored configurations none of whose rows any of `shown` states."""
    return {
        _scope_key(c): c
        for c in configurations
        if not any(
            "configurations[]." + key in paths
            for paths in shown
            for key in c
            if key not in {"name", "condition"}
        )
    }


def _read_revisions(page, identity):
    """A page with one infobox per hardware revision. What each infobox's rows state is read
    from that infobox, then what every infobox states identically becomes common and the rest
    stays with the revisions that state it, the rule validation uses. A stored fact no row
    shows keeps the scope the projection gives it: a common one only while every infobox is
    verified, a revision's while its own infobox is.
    """
    category = identity["category"]
    parsed = load_projection(page.boxes[0].params.get(PARAMETER), {})
    data = parsed if isinstance(parsed, dict) else {}
    views = _bound_views(page, data)
    reads = [
        _read_box(category, box.filled(), view or {}, rows=True)
        for box, view in zip(page.boxes, views, strict=True)
    ]
    shown = [_shown(category, r.params) for r in reads]
    visible_fields = [
        {key: fact for key, fact in r.fields.items() if "fields." + key in paths}
        for r, paths in zip(reads, shown, strict=True)
    ]
    visible_configs = [
        {_scope_key(c): c for c in r.configs if _scope_key(c) not in _hidden_configs([c], [paths])}
        for r, paths in zip(reads, shown, strict=True)
    ]
    scoped = scoped_source_ids(data.get("sources"))
    common_fields, own_fields = split_common(visible_fields, scoped)
    common_configs, own_configs = split_common(visible_configs, scoped)
    stored = {
        revision_key(r["name"]): r
        for r in data.get("revisions") or []
        if isinstance(r, dict) and isinstance(r.get("name"), str)
    }
    if all(r.reusable for r in reads):
        for key, fact in (data.get("fields") or {}).items():
            if not any("fields." + key in paths for paths in shown):
                common_fields.setdefault(key, deepcopy(fact))
        stored_configs = [
            {"name": c["name"], "condition": c.get("condition", ""), **c.get("fields", {})}
            for c in data.get("configurations") or []
            if isinstance(c, dict) and c.get("name")
        ]
        for scope, config in _hidden_configs(stored_configs, shown).items():
            common_configs.setdefault(scope, deepcopy(config))
    revisions = []
    for box, read_, paths, fields, configs in zip(
        page.boxes, reads, shown, own_fields, own_configs, strict=True
    ):
        known = stored.get(box.key) or {}
        if read_.reusable:
            for key, fact in (known.get("fields") or {}).items():
                if "fields." + key not in paths:
                    fields.setdefault(key, deepcopy(fact))
            hidden = _hidden_configs(
                [c for c in known.get("configurations") or [] if isinstance(c, dict)], [paths]
            )
            for scope, config in hidden.items():
                configs.setdefault(scope, deepcopy(config))
        revisions.append(
            {
                "name": box.label,
                # A display edit never renames the hardware revision the page stores.
                "hardware_revision": stored_hardware_revision(known)
                or label_hardware_revision(box.label),
                "fields": fields,
                "configurations": list(configs.values()),
            }
        )
    skus = merge_skus([r.skus for r in reads], [r["hardware_revision"] for r in revisions])
    bound = all(views) and len(data.get("revisions") or []) == len(page.boxes)
    return reads, common_fields, list(common_configs.values()), revisions, skus, data, bound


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
        reads, fields, configs, revisions, skus, data, bound = _read_revisions(page, identity)
        valid = bound and all(r.valid for r in reads)
        reusable = bound and all(r.reusable for r in reads)
        reconciled = reusable and not valid
        changed = set().union(*(r.changed for r in reads))
        unresolved = [
            {**item, "revision": box.label}
            for box, r in zip(page.boxes, reads, strict=True)
            for item in r.unresolved
        ]
    else:
        # One infobox is found as it always was: by the category's own template name.
        params = infobox_params(snapshot.wikitext, CATEGORIES[category]["template"])
        parsed = load_projection(params.get(PARAMETER), {})
        data = parsed if isinstance(parsed, dict) else {}
        head = _read_box(category, params, data)
        fields, configs, skus = head.fields, head.configs, head.skus
        revisions = deepcopy(data.get("revisions", [])) if head.reusable else []
        valid, reusable, reconciled = head.valid, head.reusable, head.reconciled
        changed, unresolved = head.changed, head.unresolved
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
        # A page need not store its Product ID; the one its identity derives is what a
        # revision is named under.
        product_id = record.get("product_id") or canonical_product_id(
            category, record.get("manufacturer") or "", record.get("model") or ""
        )
        named = {**record, "product_id": product_id}
        result["infoboxes"] = [
            {
                "revision_id": revision_id(product_id, item["hardware_revision"])
                if product_id
                else None,
                "name": item["name"],
                "hardware_revision": item["hardware_revision"],
                "infobox_fields": r.params,
                "display_valid": r.valid,
            }
            for item, r in zip(revisions, reads, strict=True)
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
