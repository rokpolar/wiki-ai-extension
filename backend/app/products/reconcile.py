"""The one place a page's revision infoboxes become a record.

Validation, reading a page back and draft linking read every infobox with the shared row
reader and call `reconcile`, so they cannot disagree about what a page states:

- Each box is bound to its hardware revision on its own (`bind`). What a stored record keeps
  per revision is addressed by that revision's key while the page is reconciled (`keyed`,
  `indexed`), so adding, removing or reordering an infobox moves nothing to another revision.
- Every visible row is read from its text, its sources from its own references and from the
  sources that target it. No row inherits a fact, condition or source from a stored record.
- What no row can show is kept from the stored record: at the root, or with the revision
  that stores it while that revision has an infobox.
- A fact is common when every infobox states it identically and it cites no source of one
  revision (`split_common`).

Whether a stored record still describes a page is `differing_rows`: a page whose every row
shows what the record generates for its revision may keep that record whole.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import mwparserfromhell

from app.products.infobox import VOLUME_METHOD_LABELS, research_targets, template_params
from app.products.memory import SKU_PARAM, sku_rows
from app.products.record import normalize_record
from app.products.revision_boxes import (
    Box,
    label_hardware_revision,
    merge_skus,
    revision_key,
    revision_skus,
    split_common,
    stored_hardware_revision,
)
from app.products.rows import issue, parse_skus, plain, read_rows
from app.wikitext.infobox import params_of

# A row can state a fact beside the one it names: a case's volume shows how it was measured.
RIDES_ON = {("case", "부피"): ("fields.volume_method",)}
_METHODS = {label: method for method, label in VOLUME_METHOD_LABELS.items()}
# What a fact carries that no row shows.
_UNSHOWN = frozenset({"source_ids", "tolerance", "value_origin", "derivation"})


@cache
def row_paths(category: str) -> dict[str, tuple[str, ...]]:
    """Each infobox row and the record paths it states. SKU values belong to the SKU row."""
    return {
        target["param"]: (
            *(p for p in target["record_paths"] if not p.startswith("skus[]")),
            *RIDES_ON.get((category, target["param"]), ()),
        )
        for target in research_targets(category)
    }


@cache
def _owners(category: str) -> dict[str, str]:
    return {path: param for param, paths in row_paths(category).items() for path in paths}


def shown(text) -> str:
    """A row as its reader sees it: references dropped, markup stripped, spaces collapsed."""
    return " ".join(plain(str(text or "")).split())


def _named(record: Mapping[str, Any] | None) -> list[dict]:
    return [
        r
        for r in (record or {}).get("revisions") or []
        if isinstance(r, dict) and isinstance(r.get("name"), str)
    ]


def bind(boxes: Sequence[Box], *records: Mapping[str, Any] | None) -> list[str]:
    """Each box's hardware revision, box by box: the one the first record with a revision of
    the box's `버전` stores for it, else the one its label names.
    """
    stored = [
        {revision_key(r["name"]): stored_hardware_revision(r) for r in _named(record)}
        for record in records
        if record
    ]
    return [
        next((names[box.key] for names in stored if box.key in names), None)
        or label_hardware_revision(box.label)
        for box in boxes
    ]


# ─── revision paths by key while a page is reconciled ──────────────────────

_PATH = re.compile(r"^(\$\.)?revisions\[([^\]]*)\]")
_POINTER = re.compile(r"/revisions/([^/]+)")


def _derivations(scope: Any) -> list[dict]:
    """Every derivation the facts under `scope` carry, each once."""
    found: dict[int, dict] = {}

    def walk(value):
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            derivation = value.get("derivation")
            if isinstance(derivation, dict) and isinstance(derivation.get("inputs"), list):
                found.setdefault(id(derivation), derivation)
            for child in value.values():
                walk(child)

    walk(scope)
    return list(found.values())


def _readdress(record: dict, place) -> dict:
    """`record` with the revision every conflict and derivation input names renamed by
    `place`: a conflict whose revision `place` gives None is dropped with it.
    """
    conflicts = []
    for conflict in record.get("source_conflicts") or []:
        found = _PATH.match(conflict.get("field") or "") if isinstance(conflict, dict) else None
        new = place(found[2]) if found else ""
        if found is None:
            conflicts.append(conflict)
        elif new is not None:
            rest = conflict["field"][found.end() :]
            conflicts.append({**conflict, "field": f"{found[1] or ''}revisions[{new}]{rest}"})
    record["source_conflicts"] = conflicts

    def change(pointer):
        return _POINTER.sub(lambda m: f"/revisions/{place(m[1]) or m[1]}", pointer, count=1)

    for derivation in _derivations({k: v for k, v in record.items() if k != "source_conflicts"}):
        derivation["inputs"] = [
            change(p) if isinstance(p, str) else p for p in derivation["inputs"]
        ]
    return record


def _by_key(keys: Sequence[str]):
    return lambda name: f"@{keys[int(name)]}" if name.isdigit() and int(name) < len(keys) else name


def keyed_conflicts(conflicts: Iterable[Any], keys: Sequence[str]) -> list:
    """Conflicts naming a revision by its place, `keys` each place's revision key, by key."""
    return _readdress({"source_conflicts": list(conflicts)}, _by_key(keys))["source_conflicts"]


def keyed(record: Mapping[str, Any]) -> dict:
    """A copy of `record` whose conflicts and derivations name each revision by its key."""
    out = deepcopy(dict(record))
    keys = [revision_key(stored_hardware_revision(r)) for r in out.get("revisions") or []]
    return _readdress(out, _by_key(keys))


def indexed(record: dict) -> dict:
    """`record` with every revision named by its place again, in its own order. A conflict about
    a revision the record no longer has is dropped with it.
    """
    places = {
        f"@{revision_key(stored_hardware_revision(r))}": str(index)
        for index, r in enumerate(record.get("revisions") or [])
    }
    return _readdress(record, lambda name: places.get(name, None if name[:1] == "@" else name))


# ─── one box ───────────────────────────────────────────────────────────────


@dataclass
class BoxRead:
    """What one infobox states, read with the shared row reader. `skus` is None when the box
    shows no SKU row.
    """

    box: Box
    hardware_revision: str
    params: dict
    fields: dict
    configs: dict
    skus: list | None
    errors: list = field(default_factory=list)
    questions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def key(self) -> str:
        return revision_key(self.hardware_revision)


def _ref_name(tag) -> str:
    return next(
        (str(a.value).strip() for a in tag.attributes if str(a.name).strip().casefold() == "name"),
        "",
    )


def _refs(code) -> list:
    return code.filter_tags(matches=lambda node: str(node.tag).strip().casefold() == "ref")


def ref_definitions(wikitext: str) -> dict[str, str]:
    """The contents of every named reference a page defines, by name."""
    found: dict[str, str] = {}
    for tag in _refs(mwparserfromhell.parse(wikitext or "")):
        if (name := _ref_name(tag)) and str(tag.contents or "").strip():
            found.setdefault(name, str(tag.contents))
    return found


def _defined(node, definitions: Mapping[str, str]):
    """A copy of an infobox whose references used by name carry what the page defines for
    them, so each cites what its definition cites.
    """
    code = mwparserfromhell.parse(str(node))
    for tag in _refs(code):
        name = _ref_name(tag)
        if name in definitions and not str(tag.contents or "").strip():
            tag.self_closing = False
            tag.contents = definitions[name]
    return code.filter_templates(recursive=False)[0]


def read_box(
    category: str, box: Box, hardware_revision: str, sources=(), definitions=None
) -> BoxRead:
    """Read one infobox's rows as they now stand. A SKU row names only its own revision;
    `definitions` are the page's named references (`ref_definitions`).
    """
    sources = list(sources)
    node = _defined(box.node, definitions) if definitions else box.node
    params = params_of(node)
    errors: list[dict] = []
    questions: list[dict] = []
    warnings: list[dict] = []
    fields, configs, _ = read_rows(node, category, params, sources, [], errors, questions, warnings)
    volume = fields.get("volume")
    if category == "case" and isinstance(volume, dict) and volume.get("condition") in _METHODS:
        # The row shows how the volume was measured where the generator writes it.
        method = _METHODS[volume.pop("condition")]
        fields["volume_method"] = {"value": method}
    skus = None
    if params.get(SKU_PARAM):
        own = revision_key(hardware_revision)
        rows = parse_skus(params, sources, [], errors)
        if any(revision_key(row.get("hardware_revision") or "") not in {"", own} for row in rows):
            errors.append(
                issue(
                    "sku_revision_mismatch",
                    "SKU 행의 hardware_revision이 그 인포박스의 `버전`과 다릅니다. 그 버전의 인포박스에 적으세요.",
                    field=SKU_PARAM,
                )
            )
        skus = [
            {k: v for k, v in row.items() if k != "hardware_revision"}
            for row in rows
            if revision_key(row.get("hardware_revision") or "") in {"", own}
        ]
    return BoxRead(
        box,
        hardware_revision,
        params_of(box.node),
        fields,
        configs,
        skus,
        errors,
        questions,
        warnings,
    )


# ─── a page ────────────────────────────────────────────────────────────────


def _configs(configs) -> dict:
    return {(c["name"], c.get("condition", "")): c for c in configs or []}


def _hidden(category: str, facts: Mapping[str, Any], prefix: str) -> dict:
    """The facts no infobox row shows."""
    owners = _owners(category)
    return {
        key: deepcopy(fact)
        for key, fact in facts.items()
        if key not in {"name", "condition"} and prefix + key not in owners
    }


def _add_config(configs: list, scope: tuple[str, str], facts: Mapping[str, Any]) -> None:
    found = _configs(configs).get(scope)
    if found is None:
        configs.append({"name": scope[0], "condition": scope[1], **facts})
    else:
        for key, fact in facts.items():
            found.setdefault(key, fact)


def _keep_hidden(category: str, record: dict, kept: Mapping[str, Any]) -> None:
    """Add what `kept` (keyed) stores and no row shows: root facts at the root, a revision's
    with the revision of the same key while it has an infobox.
    """
    revisions = {revision_key(r["hardware_revision"]): r for r in record["revisions"]}
    scopes = [(record, kept)]
    for stored in _named(kept):
        target = revisions.get(revision_key(stored_hardware_revision(stored)))
        if target is not None:
            scopes.append((target, stored))
    for target, stored in scopes:
        for key, fact in _hidden(category, stored.get("fields") or {}, "fields.").items():
            if key not in record["fields"]:
                target["fields"].setdefault(key, fact)
        for config in stored.get("configurations") or []:
            if facts := _hidden(category, config, "configurations[]."):
                _add_config(
                    target["configurations"], (config["name"], config.get("condition", "")), facts
                )
    # A configuration both the root and a revision state holds for every revision.
    own = {scope for r in record["revisions"] for scope in _configs(r["configurations"])}
    for scope, config in list(_configs(record["configurations"]).items()):
        if scope in own:
            record["configurations"].remove(config)
            facts = {k: v for k, v in config.items() if k not in {"name", "condition"}}
            for revision in record["revisions"]:
                _add_config(revision["configurations"], scope, deepcopy(facts))


def reconcile(
    category: str,
    reads: Sequence[BoxRead],
    kept: Mapping[str, Any] | None = None,
    *,
    scoped: Iterable[str] = (),
    conflicts: Iterable[Any] | None = None,
) -> dict:
    """The fields, configurations, revisions, SKUs and conflicts a page's revision infoboxes
    state, every row read from its text. `kept` is the stored record whose facts no row shows
    stay; `scoped` are the sources of one revision; `conflicts`, keyed, replace `kept`'s.
    """
    kept = keyed(kept) if kept else None
    common_fields, own_fields = split_common([dict(r.fields) for r in reads], scoped)
    common_configs, own_configs = split_common([dict(r.configs) for r in reads], scoped)
    if SKU_PARAM in template_params(category):
        skus = merge_skus([r.skus or [] for r in reads], [r.hardware_revision for r in reads])
    else:
        # A category whose infobox shows no SKUs keeps the stored ones of its revisions.
        present = {r.key for r in reads}
        skus = [
            deepcopy(s)
            for s in (kept or {}).get("skus") or []
            if revision_key(s.get("hardware_revision") or "") in {"", *present}
        ]
    record = {
        "fields": common_fields,
        "configurations": [deepcopy(c) for c in common_configs.values()],
        "revisions": [
            {
                "name": r.box.label,
                "hardware_revision": r.hardware_revision,
                "fields": fields,
                "configurations": [deepcopy(c) for c in configs.values()],
            }
            for r, fields, configs in zip(reads, own_fields, own_configs, strict=True)
        ],
        "skus": skus,
        "source_conflicts": list(
            conflicts if conflicts is not None else (kept or {}).get("source_conflicts", [])
        ),
    }
    if kept:
        _keep_hidden(category, record, kept)
    return indexed(record)


_CONFLICT = re.compile(r"(?:\$\.)?(?:revisions\[(\d+)\]\.)?(?:fields\.)?([a-z_]+)")


def unsettled_conflicts(category: str, record: Mapping[str, Any], reads: Sequence[BoxRead]):
    """The optional conflicts of a reconciled record that no longer name what they dispute: a
    revision's fact that is now common, a common fact that is now one revision's, or a value
    sharing its row with facts the conflict does not dispute.
    """
    found = []
    paths = row_paths(category)
    for conflict in record.get("source_conflicts") or []:
        named = _CONFLICT.fullmatch(conflict.get("field") or "")
        if conflict.get("severity") != "optional" or named is None:
            continue
        index, key = named.groups()
        row = _owners(category).get("fields." + key)
        own = [r for i, r in enumerate(reads) if index is None or int(index) == i]
        moved = (
            key in record["fields"]
            if index is not None
            else any(key in r.get("fields", {}) for r in record["revisions"])
        )
        shared = (
            row is not None
            and len(set(paths[row]) - set(RIDES_ON.get((category, row), ()))) > 1
            and any(r.params.get(row) for r in own)
        )
        if moved or shared:
            found.append(conflict)
    return found


# ─── what a record states for one revision ─────────────────────────────────


def _view(record: Mapping[str, Any], hardware_revision: str | None) -> tuple[dict, dict, list]:
    """What a record states for one hardware revision (None: the record without revisions):
    the facts every revision shares and its own, its configurations by scope, and its SKUs.
    """
    key = revision_key(hardware_revision or "")
    own = next((r for r in _named(record) if revision_key(stored_hardware_revision(r)) == key), {})
    common, mine = _configs(record.get("configurations")), _configs(own.get("configurations"))
    skus = record.get("skus") or []
    return (
        {**(record.get("fields") or {}), **(own.get("fields") or {})},
        {s: {**common.get(s, {}), **mine.get(s, {})} for s in dict.fromkeys([*common, *mine])},
        revision_skus(skus, hardware_revision) if hardware_revision is not None else skus,
    )


def generated(record: Mapping[str, Any]) -> dict[str, dict]:
    """The infobox a record generates for each of its revisions, by revision key."""
    # A page need not store its Product ID.
    boxes = normalize_record(
        {**record, "product_id": record.get("product_id") or "-"}, revision_infoboxes=True
    )["infoboxes"]
    return {
        revision_key(stored_hardware_revision(r)): boxes[index]
        for index, r in enumerate(_named(record))
        if index < len(boxes)
    }


def _stated(value):
    """What a row can show of a fact: everything but its sources and how it was derived."""
    if isinstance(value, dict):
        return {k: _stated(v) for k, v in value.items() if k not in _UNSHOWN}
    if isinstance(value, list):
        return [_stated(v) for v in value]
    return value


def _sku_set(rows) -> list[str]:
    return sorted(
        json.dumps(row, sort_keys=True, ensure_ascii=False)
        for row in sku_rows(
            {"skus": [{k: v for k, v in r.items() if k != "hardware_revision"} for r in rows]}
        )
    )


def differing_rows(
    category: str, read: BoxRead, record: Mapping[str, Any], reference: Mapping[str, str]
) -> list[str]:
    """The rows of one infobox that do not show what `record` states for its revision, given
    `reference`, the infobox the record generates for it. A row written another way that
    states the same facts shows them too.
    """
    fields, configs, skus = _view(record, read.hardware_revision)

    def facts(found_fields, found_configs, path):
        container, _, key = path.partition(".")
        if container == "fields":
            return _stated(found_fields.get(key))
        return {scope: _stated(c.get(key)) for scope, c in found_configs.items() if key in c}

    rows = []
    for param, paths in row_paths(category).items():
        mine, theirs = read.params.get(param, ""), reference.get(param, "")
        if shown(mine) == shown(theirs):
            continue
        stored = [facts(fields, configs, p) for p in paths]
        if not mine and not any(stored):
            continue  # a row the SKUs imply, which a page need not show
        if mine and theirs and [facts(read.fields, read.configs, p) for p in paths] == stored:
            continue
        rows.append(param)
    if _sku_set(read.skus or []) != _sku_set(skus) and (
        read.params.get(SKU_PARAM) or reference.get(SKU_PARAM)
    ):
        rows.append(SKU_PARAM)
    return rows


def row_sources(record: Mapping[str, Any], hardware_revision: str) -> dict[str, set[str]]:
    """The sources each row of one revision's infobox cites through the facts it shows."""
    owners = _owners(record["category"])
    fields, configs, skus = _view(record, hardware_revision)
    facts = [("fields." + key, fact) for key, fact in fields.items()]
    facts += [
        ("configurations[]." + key, fact)
        for config in configs.values()
        for key, fact in config.items()
        if key not in {"name", "condition"}
    ]
    found: dict[str, set[str]] = {}
    for path, fact in facts:
        if owners.get(path) and isinstance(fact, dict):
            found.setdefault(owners[path], set()).update(fact.get("source_ids") or [])
    for sku in skus:
        found.setdefault(SKU_PARAM, set()).update(sku.get("source_ids") or [])
    return found


def row_owner(category: str, key: str) -> str | None:
    """The infobox row that shows a field or configuration value, if any."""
    owners = _owners(category)
    return owners.get("fields." + key) or owners.get("configurations[]." + key)
