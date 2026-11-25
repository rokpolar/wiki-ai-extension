"""Read current wiki facts; audit Records never override a newer wiki revision."""

import re
from copy import deepcopy
from dataclasses import dataclass
from functools import cache
from types import SimpleNamespace

from app.products.facts import out_of_scope
from app.products.infobox import (
    conditional_infobox_fields,
    rendered_infobox,
    research_targets,
)
from app.products.memory import SKU_CATEGORIES, SKU_PARAM, load_sku_rows
from app.products.memory import infobox_fields as memory_infobox_fields
from app.products.normalize import canonical_product_id, identity_key
from app.products.page_identity import strip_maker
from app.products.projection import CONTRACT, PARAMETER, display_hash, load_projection
from app.products.reconcile import (
    RIDES_ON,
    bind,
    differing_rows,
    generated,
    read_box,
    reconcile,
    ref_definitions,
    row_owner,
    row_paths,
)
from app.products.record import normalize_record, sku_scope
from app.products.revision_boxes import (
    BoxKind,
    PageBoxes,
    common_view,
    page_boxes,
    revision_id,
    revision_key,
    revision_views,
    scoped_source_ids,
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
        if kind == "quantity" and spec.get("larger_unit"):
            # Shown in the larger unit (18 TB): read as the parser reads it.
            try:
                canonical_text(spec, text)
                return parse(spec, text)
            except (ValueProblem, ValueError, TypeError, KeyError):
                return None
    if kind == "bool" and text in {"예", "아니요"}:
        return {"value": text == "예"}
    if kind == "enum":
        # Any case of a label or a stored key, as the row parser reads it: pages laid out
        # before a label existed show the key (`bronze`).
        for value in spec["choices"]:
            if text.casefold() in {
                spec.get("labels", {}).get(value, value).casefold(),
                value.casefold(),
            }:
                return {"value": value}
    if kind in {"dimensions", "date", "price", "warranty", "number_set"}:
        try:
            canonical_text(spec, text)
            return parse(spec, text)
        except (ValueProblem, ValueError, TypeError, KeyError):
            return None
    # Free-form composites stay raw; do not guess axes or configuration conditions.
    return None


def _same_choices(spec, left, right):
    """Whether two texts of one choice cell name the same stored choices."""
    try:
        return parse(spec, left) == parse(spec, right)
    except (ValueProblem, ValueError, TypeError, KeyError):
        return False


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
    # Cells that hold only choices: an enum, or a list of them.
    choice_specs = {
        spec["param"]: spec
        for spec in schema["fields"].values()
        if spec.get("param")
        and (
            spec.get("kind") == "enum"
            or (spec.get("kind") == "list" and spec.get("item", {}).get("kind") == "enum")
        )
    }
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
            if category in SKU_CATEGORIES:
                expected.update(memory_infobox_fields({**data, "category": category}))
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
            if param in choice_specs and _same_choices(choice_specs[param], value, display[param]):
                # Rendered before its label existed (`bronze` for `Bronze`, `sfx_l` for
                # `SFX-L`): the same stored choices, so the page shows what was hashed.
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
def _affected_paths(category, targets, changed):
    affected = {
        path for target in targets if target["param"] in changed for path in target["record_paths"]
    }
    for (owner, param), paths in RIDES_ON.items():
        if category == owner and param in changed:
            affected.update(paths)
    return affected


def _changed_targets(targets, changed, params):
    """Research targets whose visible parameter changed and still holds a value."""
    return [t for t in targets if t["param"] in changed and params.get(t["param"])]


def _shares_quantity(schema, param) -> bool:
    return any(
        s.get("param") == param and s["kind"] == "quantity" for s in schema["fields"].values()
    )


def _read_fields(schema, params, data, valid, reusable, affected, changed_targets, unresolved):
    if valid:
        fields = deepcopy(data.get("fields", {}))
    else:
        fields = deepcopy(data["fields"]) if reusable else {}
        failed: dict[str, list[str]] = {}
        read_params: set[str] = set()
        for key, spec in schema["fields"].items():
            param = spec.get("param")
            if reusable and "fields." + key not in affected:
                continue
            fields.pop(key, None)
            text = params.get(param, "")
            value = _value(text, spec)
            if (
                value is not None
                and spec["kind"] == "number_set"
                and _shares_quantity(schema, param)
            ):
                # A one-item set beside a quantity is one value the quantity did not read.
                value = value if len(value.get("items", [])) > 1 else None
            if value is not None:
                fields[key] = value
                read_params.add(param)
            elif text:
                failed.setdefault(param, []).append(key)
        # A row read by one of the fields sharing it (용량 as one size or a family's list)
        # is resolved; the others simply do not describe it.
        for param, keys in failed.items():
            if param not in read_params:
                unresolved.extend({"field": key, "raw_value": params[param]} for key in keys)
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

    revisions = data.get("revisions", [])
    if not (
        data.get("version") == CONTRACT["version"]
        and data.get("category") == category
        and isinstance(data.get("identity", {}), dict)
        and isinstance(data.get("fields"), dict)
        and isinstance(data.get("configurations", []), list)
        and all(config(c, True) for c in data.get("configurations", []))
        and isinstance(data.get("skus", []), list)
        and all(isinstance(s, dict) for s in data.get("skus", []))
        and isinstance(revisions, list)
        and all(
            isinstance(r, dict)
            and isinstance(r.get("name"), str)
            and isinstance(r.get("fields", {}), dict)
            and isinstance(r.get("configurations", []), list)
            and all(config(c, False) for c in r.get("configurations", []))
            for r in revisions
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


def _trusted(stored, category):
    """Whether a stored record passes the rules of a page with one infobox per revision. A page
    need not store its Product ID; the record is checked under the one it derives.
    """
    named = {
        **stored,
        "product_id": stored.get("product_id")
        or canonical_product_id(
            category, stored.get("manufacturer") or "", stored.get("model") or ""
        ),
    }
    normalized = normalize_record(named, revision_infoboxes=True)
    return normalized["ok"] and not normalized["unsupported_fields"]


def _bound(page, data, stored):
    """For each infobox, whether the projection binds it: the infobox of its revision, in its
    place, showing exactly the display the projection hashed. The top level is the first's.
    """
    entries, revisions = data.get("infoboxes"), stored["revisions"]
    if not (
        isinstance(entries, list)
        and len(entries) == len(revisions) == len(page.boxes)
        and all(isinstance(e, dict) for e in entries)
        and data.get("display_hash") == entries[0].get("display_hash")
        and data.get("display_fields") == entries[0].get("display_fields")
    ):
        return [False] * len(page.boxes)
    displayed = _displayed_params(stored["category"])
    found = []
    for box, revision, entry in zip(page.boxes, revisions, entries, strict=True):
        keys, display = _display(box.params, entry)
        found.append(
            bool(
                display
                and revision_key(revision["name"]) == box.key
                and entry.get("hardware_revision") == stored_hardware_revision(revision)
                and entry.get("display_hash") == display_hash(display)
                and not any(box.params.get(k, "").strip() and k not in keys for k in displayed)
            )
        )
    return found


def _unresolved(category, read_):
    """The rows of one infobox the shared reader could not read into facts."""
    paths = row_paths(category)
    found = []
    for item in [*read_.errors, *read_.questions]:
        param = item.get("field", "")
        names = (
            ["skus"]
            if param == SKU_PARAM
            else [path.removeprefix("fields.") for path in paths.get(param, ())] or [param]
        )
        for name in names:
            entry = {
                "field": name,
                "raw_value": read_.params.get(param, ""),
                "revision": read_.box.label,
            }
            if entry not in found:
                found.append(entry)
    return found


def _drop_foreign_citations(read_, sources, stored):
    """Drop from one infobox's facts each citation of a source for another model or hardware
    revision, by the rule validation holds them to. Returns each row that cited one, with why.
    """
    model = stored.get("model")
    if not (model and isinstance(model, str)):
        return []
    scope = {"model": model, "hardware_revision": read_.hardware_revision, "variant": None}
    # A stored source without a readable scope stays cited as its row cites it.
    scoped = {
        s.get("source_id"): s
        for s in sources
        if isinstance(s.get("applies_to"), dict) and isinstance(s["applies_to"].get("model"), str)
    }
    facts = [(key, fact, scope) for key, fact in read_.fields.items()]
    facts += [
        ("configurations[]." + key, fact, scope)
        for config in read_.configs.values()
        for key, fact in config.items()
        if key not in {"name", "condition"}
    ]
    variant = stored.get("variant")
    facts += [
        ("skus", sku, sku_scope({**scope, "variant": variant}, sku)) for sku in read_.skus or []
    ]
    found = []
    for name, fact, fact_scope in facts:
        if not isinstance(fact, dict):
            continue
        kept = []
        for source_id in fact.get("source_ids") or []:
            source = scoped.get(source_id)
            keys = out_of_scope(source, fact_scope, revision_names=True) if source else []
            if not keys:
                kept.append(source_id)
                continue
            param = (
                SKU_PARAM if name == "skus" else row_owner(read_.box.category, name.split(".")[-1])
            )
            entry = {
                "field": name,
                "raw_value": read_.params.get(param, ""),
                "revision": read_.box.label,
                "reason": "model_conflict" if "model" in keys else "revision_conflict",
            }
            if entry not in found:
                found.append(entry)
        if "source_ids" in fact:
            fact["source_ids"] = kept
    return found


@dataclass
class _RevisionPage:
    reads: list
    record: dict
    data: dict
    valid: bool
    reusable: bool
    display_valid: list
    changed: set
    unresolved: list


def _read_revisions(page, identity, wikitext):
    """A page with one infobox per hardware revision, read against the record its projection
    stores. That record is certified only when it passes the revision rules, binds every
    infobox in order, and generates what each infobox shows; otherwise every row is read from
    its text, and what no row shows is kept from it.
    """
    category = identity["category"]
    parsed = load_projection(page.boxes[0].params.get(PARAMETER), {})
    data = parsed if isinstance(parsed, dict) else {}
    stored = _stored_record(data, category, identity) if data else None
    compared = stored if stored and _trusted(stored, category) else None
    hardware = bind(page.boxes, compared)
    if len({revision_key(h) for h in hardware}) != len(hardware):
        # Two infoboxes bound to one revision: the stored record cannot speak for the page.
        compared, hardware = None, bind(page.boxes)
    # A row cites a stored source only by its own reference.
    cite = [
        {**s, "targets": []} for s in (stored or {}).get("sources") or [] if isinstance(s, dict)
    ]
    definitions = ref_definitions(wikitext)
    reads = [
        read_box(category, box, h, cite, definitions)
        for box, h in zip(page.boxes, hardware, strict=True)
    ]
    foreign = [item for r in reads for item in _drop_foreign_citations(r, cite, stored or {})]
    bound = _bound(page, data, compared) if compared else [False] * len(reads)
    references = generated(compared) if compared else {}
    differing = [
        differing_rows(category, r, compared, references.get(r.key, {})) if compared else []
        for r in reads
    ]
    display_valid = [b and not d for b, d in zip(bound, differing, strict=True)]
    valid = bool(compared) and all(display_valid)
    record = (
        compared
        if valid
        else {
            **(stored or {}),
            **identity,
            **reconcile(category, reads, compared, scoped=scoped_source_ids(data.get("sources"))),
        }
    )
    return _RevisionPage(
        reads,
        record,
        data,
        valid,
        compared is not None,
        display_valid,
        {row for rows in differing for row in rows},
        [*(item for r in reads for item in _unresolved(category, r)), *foreign],
    )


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
        fields, configs, skus, revisions, unresolved, conflicts = {}, [], [], [], [], []
        valid = reusable = reconciled = False
        changed = set()
    elif page.kind is BoxKind.REVISIONS:
        found = _read_revisions(page, identity, snapshot.wikitext)
        data, valid, reusable = found.data, found.valid, found.reusable
        fields, configs = found.record["fields"], found.record["configurations"]
        skus, revisions = found.record["skus"], found.record["revisions"]
        conflicts = deepcopy(found.record["source_conflicts"]) if reusable else []
        reconciled = reusable and not valid
        changed, unresolved = found.changed, found.unresolved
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
        conflicts = deepcopy(data.get("source_conflicts", [])) if reusable else []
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
        "source_conflicts": conflicts,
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
                "display_valid": valid_box,
            }
            for r, valid_box in zip(found.reads, found.display_valid, strict=True)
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


def removed_revisions(before: str, after: str) -> list[str]:
    """The `버전` of each revision infobox of `before` whose hardware revision `after` no longer
    has an infobox for. A relabeled infobox that keeps its hardware revision removes nothing.
    """
    old = page_boxes(before)
    if not old.has_revisions:
        return []
    new = page_boxes(after)

    def certified(text, page):
        observed = read(
            SimpleNamespace(wikitext=text, revision_id=None), {"category": page.category}
        )
        return observed["record"] if observed["projection_valid"] else None

    stored = certified(before, old)
    kept = (
        {revision_key(h) for h in bind(new.boxes, stored, certified(after, new))}
        if new.has_revisions and new.category == old.category
        else set()
    )
    return [
        box.label
        for box, hardware in zip(old.boxes, bind(old.boxes, stored), strict=True)
        if revision_key(hardware) not in kept
    ]


def projection_dropped(before: str, after: str) -> bool:
    """Whether a revision page that stored a projection is now one without it."""
    old, new = page_boxes(before), page_boxes(after)
    return bool(
        old.has_revisions
        and old.first.params.get(PARAMETER)
        and new.has_revisions
        and not new.first.params.get(PARAMETER)
    )
