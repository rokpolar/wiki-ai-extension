"""The one place a page's revision infoboxes and the record compared with them become a record.

Validation compares a candidate with the wiki revision it edits, reading a page compares it with
the projection it stores, and draft linking compares it with the linked Product Record. All three
read every infobox with the shared row reader and call `reconcile`, so they cannot disagree about
what an edit keeps:

- Each box is bound to its hardware revision on its own (`bind`), and everything a stored record
  keeps per revision is addressed by that revision's key while the page is reconciled (`keyed`,
  `indexed`), so adding, removing or reordering an infobox moves nothing to another revision.
- Rows win, value by value. A row its reader sees as the compared record's infobox shows it keeps
  the stored facts behind it; a changed row is read from its text, and each value it still states
  as stored keeps its stored sources; a cleared row clears its facts. What no row can show stays
  with the revision that stores it, and never reaches an infobox the compared record did not have.
- A fact is common when every infobox states it identically and it cites no source of one
  revision (`split_common`).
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

from app.products.infobox import research_targets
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
from app.products.rows import cited, issue, linked, parse_skus, plain, read_rows, states_same
from app.wikitext.infobox import params_of

# A row can state a fact beside the one it names: a case's volume shows how it was measured.
RIDES_ON = {("case", "부피"): ("fields.volume_method",)}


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

_PATH = re.compile(r"^(\$\.)?revisions\[(\d+)\]")
_KEYED_PATH = re.compile(r"^(\$\.)?revisions\[@([^\]]*)\]")
_POINTER = re.compile(r"/revisions/(\d+)(?=/|$)")
_KEYED_POINTER = re.compile(r"/revisions/@([^/]*)")


def _pointers(value, change, seen=None):
    """Apply `change` to every derivation input pointer in `value`, once per derivation."""
    seen = set() if seen is None else seen
    if isinstance(value, list):
        for item in value:
            _pointers(item, change, seen)
    elif isinstance(value, dict):
        derivation = value.get("derivation")
        if (
            isinstance(derivation, dict)
            and isinstance(derivation.get("inputs"), list)
            and id(derivation) not in seen
        ):
            seen.add(id(derivation))
            derivation["inputs"] = [
                change(pointer) if isinstance(pointer, str) else pointer
                for pointer in derivation["inputs"]
            ]
        for child in value.values():
            _pointers(child, change, seen)


def keyed_conflicts(conflicts: Iterable[Any], keys: Sequence[str]) -> list:
    """Conflicts that name a revision by its place, `keys` being each place's revision key, each
    naming it by key instead.
    """

    def by_key(conflict):
        found = _PATH.match(conflict.get("field") or "") if isinstance(conflict, dict) else None
        if found is None or int(found[2]) >= len(keys):
            return conflict
        rest = conflict["field"][found.end() :]
        return {**conflict, "field": f"{found[1] or ''}revisions[@{keys[int(found[2])]}]{rest}"}

    return [by_key(conflict) for conflict in conflicts]


def keyed(record: Mapping[str, Any]) -> dict:
    """A copy of `record` whose conflicts and derivations name each revision by its key."""
    out = deepcopy(dict(record))
    keys = [revision_key(stored_hardware_revision(r)) for r in out.get("revisions") or []]
    out["source_conflicts"] = keyed_conflicts(out.get("source_conflicts") or [], keys)

    def change(pointer):
        def place(m):
            index = int(m[1])
            return f"/revisions/@{keys[index]}" if index < len(keys) else m[0]

        return _POINTER.sub(place, pointer, count=1)

    _pointers(out, change)
    return out


def indexed(record: dict) -> dict:
    """`record` with every revision named by its place again, in its own order. A conflict about
    a revision the record no longer has is dropped with it.
    """
    places = {
        revision_key(stored_hardware_revision(r)): index
        for index, r in enumerate(record.get("revisions") or [])
    }
    conflicts = []
    for conflict in record.get("source_conflicts") or []:
        found = (
            _KEYED_PATH.match(conflict.get("field") or "") if isinstance(conflict, dict) else None
        )
        if found is None:
            conflicts.append(conflict)
        elif found[2] in places:
            rest = conflict["field"][found.end() :]
            conflicts.append(
                {**conflict, "field": f"{found[1] or ''}revisions[{places[found[2]]}]{rest}"}
            )
    record["source_conflicts"] = conflicts

    def change(pointer):
        return _KEYED_POINTER.sub(
            lambda m: f"/revisions/{places[m[1]]}" if m[1] in places else m[0], pointer, count=1
        )

    _pointers(record, change)
    return record


# ─── one box ───────────────────────────────────────────────────────────────


@dataclass
class BoxRead:
    """What one infobox states, read with the shared row reader. `skus` is None when the box
    shows no SKU row; `new_ids` are the sources each row newly points at.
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
    new_ids: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return revision_key(self.hardware_revision)


def read_box(category: str, box: Box, hardware_revision: str, sources=()) -> BoxRead:
    """Read one infobox's rows as they now stand. A SKU row names only its own revision."""
    sources = list(sources)
    params = params_of(box.node)
    errors: list[dict] = []
    questions: list[dict] = []
    warnings: list[dict] = []
    fields, configs, _ = read_rows(
        box.node, category, params, sources, [], errors, questions, warnings
    )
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
    explicit = {
        s["source_id"]
        for s in sources
        if any(str(t).startswith("infobox:") for t in s.get("targets", []))
    }
    new_ids = {}
    for param, raw in params.items():
        ids = linked(sources, "infobox:" + param, raw) if raw else []
        refs = set(cited(mwparserfromhell.parse(raw), sources)) if "<ref" in raw.casefold() else ()
        new_ids[param] = [i for i in ids if i in explicit or i in refs]
    return BoxRead(
        box, hardware_revision, params, fields, configs, skus, errors, questions, warnings, new_ids
    )


UNCHANGED, CHANGED, CLEARED, HIDDEN = "unchanged", "changed", "cleared", "hidden"


def _sku_display(rows) -> list:
    return sku_rows(
        {"skus": [{k: v for k, v in r.items() if k != "hardware_revision"} for r in rows]}
    )


def _bare(row) -> dict:
    return {k: v for k, v in row.items() if k not in {"source_ids", "hardware_revision"}}


@dataclass
class _View:
    """What the compared record states for one revision, and the infobox it generates for it."""

    fields: dict
    configs: dict
    skus: list
    reference: dict


def _statuses(category, read: BoxRead, reference: Mapping[str, str]) -> dict[str, str]:
    """How each row of the box stands against the compared record's infobox for its revision."""
    statuses = {}
    for param in [*row_paths(category), SKU_PARAM]:
        mine, theirs = read.params.get(param), reference.get(param)
        if not mine:
            statuses[param] = CLEARED if theirs else HIDDEN
        elif param == SKU_PARAM:
            same = read.skus is not None and _sku_display(read.skus) == _sku_display(
                parse_skus({SKU_PARAM: theirs}, [], [], []) if theirs else []
            )
            statuses[param] = UNCHANGED if same else CHANGED
        else:
            statuses[param] = UNCHANGED if shown(mine) == shown(theirs) else CHANGED
    return statuses


def _box_facts(category, read: BoxRead, view: _View | None):
    """The facts, configurations and SKUs of one box: its rows win, value by value, over what
    the compared record stores for its revision.
    """
    if view is None:
        return dict(read.fields), dict(read.configs), list(read.skus or []), set()
    statuses = _statuses(category, read, view.reference)
    owners = _owners(category)

    def kept(old, param):
        old = deepcopy(old)
        ids = old.get("source_ids", [])
        added = [i for i in read.new_ids.get(param, []) if i not in ids]
        return {**old, "source_ids": [*ids, *added]} if added else old

    def choose(path, old, new):
        param = owners.get(path)
        status = statuses.get(param, HIDDEN) if param else HIDDEN
        if status == UNCHANGED:
            return None if old is None else kept(old, param)
        if status == CHANGED:
            if new is None:
                return None
            return kept(old, param) if old is not None and states_same(old, new) else new
        return None if status == CLEARED or old is None else deepcopy(old)

    fields = {}
    for key in dict.fromkeys([*view.fields, *read.fields]):
        value = choose("fields." + key, view.fields.get(key), read.fields.get(key))
        if value is not None:
            fields[key] = value
    configs = {}
    for scope in dict.fromkeys([*view.configs, *read.configs]):
        old, new = view.configs.get(scope, {}), read.configs.get(scope, {})
        config: dict[str, Any] = {"name": scope[0], "condition": scope[1]}
        for key in dict.fromkeys(k for k in [*old, *new] if k not in {"name", "condition"}):
            value = choose("configurations[]." + key, old.get(key), new.get(key))
            if value is not None:
                config[key] = value
        if len(config) > 2:
            configs[scope] = config
    status = statuses[SKU_PARAM]
    if status == UNCHANGED:
        skus = [kept(s, SKU_PARAM) for s in view.skus]
    elif status == CHANGED:
        skus = []
        for row in read.skus or []:
            match = next((s for s in view.skus if _bare(s) == _bare(row)), None)
            skus.append(kept(match, SKU_PARAM) if match is not None else row)
    else:
        skus = [] if status == CLEARED else deepcopy(view.skus)
    changed = {param for param, status in statuses.items() if status in {CHANGED, CLEARED}}
    return fields, configs, skus, changed


def _configs(configs) -> dict:
    return {(c["name"], c.get("condition", "")): c for c in configs or []}


def _views(compared: Mapping[str, Any] | None) -> dict:
    """What the compared record states for each revision key. A record without revisions states
    the same for every infobox (key None).
    """
    if not compared:
        return {}
    keyed_record = keyed(compared)
    # The infoboxes it generates are what an unchanged page shows; a page need not store its ID.
    boxes = normalize_record({**compared, "product_id": compared.get("product_id") or "-"})[
        "infoboxes"
    ]
    common = (keyed_record.get("fields") or {}, _configs(keyed_record.get("configurations")))
    revisions = keyed_record.get("revisions") or []
    if not revisions:
        reference = boxes[0] if boxes else {}
        return {None: _View(common[0], common[1], keyed_record.get("skus") or [], reference)}
    views = {}
    for index, revision in enumerate(revisions):
        hardware = stored_hardware_revision(revision)
        own = _configs(revision.get("configurations"))
        views[revision_key(hardware)] = _View(
            {**common[0], **(revision.get("fields") or {})},
            {
                scope: {**common[1].get(scope, {}), **own.get(scope, {})}
                for scope in dict.fromkeys([*common[1], *own])
            },
            revision_skus(keyed_record.get("skus") or [], hardware),
            boxes[index] if index < len(boxes) else {},
        )
    return views


@dataclass
class Reconciled:
    """The record a page's infoboxes state, and for each box the rows that differ from what the
    compared record's infobox for its revision shows.
    """

    record: dict
    changed: list[set]


def reconcile(
    category: str,
    reads: Sequence[BoxRead],
    compared: Mapping[str, Any] | None = None,
    *,
    scoped: Iterable[str] = (),
    conflicts: Iterable[Any] | None = None,
) -> Reconciled:
    """The fields, configurations, revisions, SKUs and conflicts a page's revision infoboxes state,
    read against `compared`. `scoped` are the sources of one revision; `conflicts`, keyed, replace
    the compared record's.
    """
    views = _views(compared)
    whole = None in views
    per_box = [_box_facts(category, r, views.get(None if whole else r.key)) for r in reads]
    scoped = set(scoped)
    common_fields, own_fields = split_common([b[0] for b in per_box], scoped)
    common_configs, own_configs = split_common([b[1] for b in per_box], scoped)
    record = {
        "fields": common_fields,
        "configurations": list(common_configs.values()),
        "revisions": [
            {
                "name": r.box.label,
                "hardware_revision": r.hardware_revision,
                "fields": fields,
                "configurations": list(configs.values()),
            }
            for r, fields, configs in zip(reads, own_fields, own_configs, strict=True)
        ],
        "skus": merge_skus([b[2] for b in per_box], [r.hardware_revision for r in reads]),
        "source_conflicts": list(
            conflicts
            if conflicts is not None
            else keyed(compared).get("source_conflicts", [])
            if compared
            else []
        ),
    }
    return Reconciled(indexed(record), [b[3] for b in per_box])


def _skus(skus) -> list[str]:
    """SKUs as a set: their order is not meaning."""
    return sorted(json.dumps(s, sort_keys=True, ensure_ascii=False) for s in skus or [])


def revision_view(record: Mapping[str, Any], hardware_revision: str) -> tuple[dict, dict, list]:
    """What a record states for one hardware revision: its facts, its configurations by scope
    and its SKUs, each without the revision it names.
    """
    key = revision_key(hardware_revision)
    own = next((r for r in _named(record) if revision_key(stored_hardware_revision(r)) == key), {})
    common, mine = _configs(record.get("configurations")), _configs(own.get("configurations"))
    return (
        {**(record.get("fields") or {}), **(own.get("fields") or {})},
        {scope: {**common.get(scope, {}), **mine.get(scope, {})} for scope in [*common, *mine]},
        _skus(
            {k: v for k, v in s.items() if k != "hardware_revision"}
            for s in revision_skus(record.get("skus") or [], hardware_revision)
        ),
    )


def differing_rows(category: str, a: Mapping, b: Mapping, hardware_revision: str) -> list[str]:
    """The rows whose facts two records state differently for one hardware revision."""
    owners = _owners(category)
    (fa, ca, sa), (fb, cb, sb) = (revision_view(r, hardware_revision) for r in (a, b))
    rows = {owners.get("fields." + k, k) for k in {*fa, *fb} if fa.get(k) != fb.get(k)}
    for scope in {*ca, *cb}:
        x, y = ca.get(scope, {}), cb.get(scope, {})
        rows |= {owners.get("configurations[]." + k, k) for k in {*x, *y} if x.get(k) != y.get(k)}
    if sa != sb:
        rows.add(SKU_PARAM)
    order = list(row_paths(category))
    return sorted(rows, key=lambda row: (order.index(row) if row in order else len(order), row))


def row_sources(record: Mapping[str, Any], hardware_revision: str) -> dict[str, set[str]]:
    """The sources each row of one revision's infobox cites through the facts it shows."""
    owners = _owners(record["category"])
    fields, configs, _ = revision_view(record, hardware_revision)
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
    for sku in revision_skus(record.get("skus") or [], hardware_revision):
        found.setdefault(SKU_PARAM, set()).update(sku.get("source_ids") or [])
    return found


def same_record(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Whether two records state the same, revision by revision and in the same order. The order
    of configurations and SKUs is not meaning; a conflict's is kept.
    """

    def scopes(record):
        return [
            (
                scope.get("name"),
                stored_hardware_revision(scope) if scope is not record else "",
                scope.get("fields") or {},
                _configs(scope.get("configurations")),
            )
            for scope in [record, *_named(record)]
        ]

    return (
        scopes(a) == scopes(b)
        and _skus(a.get("skus")) == _skus(b.get("skus"))
        and (a.get("source_conflicts") or []) == (b.get("source_conflicts") or [])
    )
