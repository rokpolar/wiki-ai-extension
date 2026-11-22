"""The one place a page's revision infoboxes become a record.

Validation, reading a page back and draft linking read every infobox with the shared row
reader and call `reconcile`, so they cannot disagree about what a page states:

- Each box is bound to its hardware revision on its own (`bind`). What a stored record keeps
  per revision is addressed by that revision's key while the page is reconciled (`keyed`,
  `indexed`), so adding, removing or reordering an infobox moves nothing to another revision.
- Every visible row is read from its text, its sources from its own references and from the
  sources that target it. No row inherits a fact, condition or source from a stored record;
  a row stating what the stored record states in the same scope keeps how it was derived.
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

from app.products.derivation import check_derivation
from app.products.derivation import pointer as derivation_pointer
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
    documents: Iterable[str] = (),
) -> dict:
    """The fields, configurations, revisions, SKUs and conflicts a page's revision infoboxes
    state, every row read from its text. `kept` is the stored record whose facts no row shows
    stay, and whose facts a row still states in the same scope keep how they were derived;
    `scoped` are the sources of one revision; `conflicts`, keyed, replace `kept`'s;
    `documents` are the sources for the whole document, which back no calculated fact.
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
    if not kept:
        return indexed(record)
    _keep_hidden(category, record, kept)
    derived = _keep_derived(record, kept)
    record = indexed(record)
    _settle_derived(record, derived, set(documents))
    return record


# ─── citing a row of an unchanged page ─────────────────────────────────────


def _row_target(target: str) -> tuple[str, str | None] | None:
    """The row a source target names and the `버전` it is limited to, if any."""
    base, at, scope = target.rpartition("@")
    if not (at and base.startswith("infobox:")):
        base, scope = target, None
    return (base.removeprefix("infobox:"), scope) if base.startswith("infobox:") else None


def _cite(fact: Any, source_id: str) -> None:
    if isinstance(fact, dict) and source_id not in fact.setdefault("source_ids", []):
        fact["source_ids"].append(source_id)


def _facts(record: dict, path: str, places: Sequence[int] | None = None) -> list:
    """The facts at `path` (`fields.<key>` or `configurations[].<key>`): common and every
    revision's, or those of the revisions at `places`.
    """
    container, _, key = path.partition(".")
    revisions = record["revisions"]
    holders = [record, *revisions] if places is None else [revisions[i] for i in places]
    if container == "fields":
        return [(holder.get("fields") or {}).get(key) for holder in holders]
    return [c.get(key) for holder in holders for c in holder.get("configurations") or []]


def _split(record: dict, path: str) -> None:
    """Make the common fact at `path` each revision's own. A configuration is common or each
    revision's as a whole, so all of a common one that holds the fact moves.
    """
    container, _, key = path.partition(".")
    if container == "fields":
        if key in record["fields"]:
            fact = record["fields"].pop(key)
            for revision in record["revisions"]:
                revision.setdefault("fields", {}).setdefault(key, deepcopy(fact))
        return
    for config in [c for c in record["configurations"] if key in c]:
        record["configurations"].remove(config)
        scope = (config["name"], config.get("condition", ""))
        facts = {k: v for k, v in config.items() if k not in {"name", "condition"}}
        for revision in record["revisions"]:
            _add_config(revision.setdefault("configurations", []), scope, deepcopy(facts))


def cite_rows(category: str, record: dict, sources: Iterable[Any], labels: Sequence[str]) -> dict:
    """`record`, which an unchanged page keeps whole, with each source that targets an infobox
    row added to the facts that row shows: `infobox:<칸>` in every infobox, `infobox:<칸>@<버전>`
    in that 버전's alone, whose common fact becomes each revision's own. `labels` are the
    infoboxes' `버전`, in the order of the record's revisions. A calculated fact cites its inputs'
    sources. A source for the whole document backs no row of an unchanged page.
    """
    paths = row_paths(category)
    keys = [revision_key(label) for label in labels]
    for source in sources:
        for target in source.get("targets") or [] if isinstance(source, dict) else []:
            found = _row_target(str(target))
            if found is None:
                continue
            param, scope = found
            places = None
            if scope is not None:
                places = [i for i, key in enumerate(keys) if key == revision_key(scope)]
            if param == SKU_PARAM:
                if places:
                    _split_skus(record)
                own = {
                    revision_key(stored_hardware_revision(record["revisions"][i]))
                    for i in places or []
                }
                for sku in record["skus"]:
                    if places is None or revision_key(sku.get("hardware_revision") or "") in own:
                        _cite(sku, source["source_id"])
                continue
            for path in paths.get(param, ()):
                if path in RIDES_ON.get((category, param), ()) or places == []:
                    continue
                if places is not None:
                    _split(record, path)
                for fact in _facts(record, path, places):
                    _cite(fact, source["source_id"])
    _split_derived(record)
    repoint(record)
    _cite_inputs(record)
    return record


def _split_skus(record: dict) -> None:
    """Make each SKU every revision lists each revision's own, as a re-read row does when one
    revision's row cites a source the other's does not.
    """
    record["skus"] = [
        tagged
        for sku in record["skus"]
        for tagged in (
            [sku]
            if revision_key(sku.get("hardware_revision") or "")
            else [
                {**deepcopy(sku), "hardware_revision": stored_hardware_revision(r)}
                for r in record["revisions"]
            ]
        )
    ]


def _split_derived(record: dict) -> None:
    """Make each common calculated fact whose input a citation split each revision's own, so
    that each revision's is calculated from that revision's input.
    """
    while True:
        moved = next(
            (
                path
                for prefix, path, fact in _derived_facts(record)
                if not prefix
                and isinstance(fact, dict)
                and isinstance(fact.get("derivation"), dict)
                and not all(
                    isinstance(p, str) and _resolves(record, p)
                    for p in fact["derivation"].get("inputs") or []
                )
            ),
            None,
        )
        if moved is None:
            return
        container, *_, key = moved.strip("/").split("/")
        _split(record, f"{container}.{key}")


def _cite_inputs(record: dict) -> None:
    """Give each calculated fact its inputs' sources, through every step of a chain."""
    added = True
    while added:
        added = False
        for _, _, fact in _derived_facts(record):
            derivation = fact.get("derivation") if isinstance(fact, dict) else None
            if not isinstance(derivation, dict):
                continue
            for path in derivation.get("inputs") or []:
                if not (isinstance(path, str) and _resolves(record, path)):
                    continue
                for source_id in derivation_pointer(record, path).get("source_ids") or []:
                    if source_id not in fact.setdefault("source_ids", []):
                        fact["source_ids"].append(source_id)
                        added = True


def unmatched_targets(record: Mapping[str, Any], sources: Iterable[Any]) -> list[tuple[str, str]]:
    """Each `infobox:<칸>` or `infobox:<칸>@<버전>` target, with its source, that backs no fact
    of a revision page's `record`: no infobox of that 버전, or no fact its row shows there.
    """
    revisions = {revision_key(r["name"]): stored_hardware_revision(r) for r in _named(record)}
    rows = {key: row_sources(record, hardware) for key, hardware in revisions.items()}
    found = []
    for source in sources:
        for target in source.get("targets") or [] if isinstance(source, dict) else []:
            named = _row_target(str(target))
            if named is None:
                continue
            param, scope = named
            reached = rows.values() if scope is None else [rows.get(revision_key(scope), {})]
            if not any(source.get("source_id") in cited.get(param, ()) for cited in reached):
                found.append((target, source.get("source_id")))
    return found


# ─── derivations ───────────────────────────────────────────────────────────

# What a fact carries beside what its row states and its sources.
_DERIVED = ("value_origin", "derivation", "tolerance")


def _keep_derived(record: dict, kept: Mapping[str, Any]) -> dict[int, list]:
    """Give each fact a row states as `kept` (keyed) states it, in the same scope (common, or
    the revision of the same key), how `kept` derived it. Returns those facts, by id, with the
    sources they were read with.
    """
    stored = {revision_key(stored_hardware_revision(r)): r for r in _named(kept)}
    holders = [(record, kept)] + [
        (r, stored[revision_key(r["hardware_revision"])])
        for r in record["revisions"]
        if revision_key(r["hardware_revision"]) in stored
    ]
    derived: dict[int, list] = {}

    def keep(fact, old):
        if (
            isinstance(fact, dict)
            and isinstance(old, dict)
            and any(key in old for key in _DERIVED)
            and _stated(fact) == _stated(old)
        ):
            fact.update({key: deepcopy(old[key]) for key in _DERIVED if key in old})
            derived[id(fact)] = list(fact.get("source_ids") or [])

    for holder, old in holders:
        old_fields = old.get("fields") or {}
        for key, fact in holder["fields"].items():
            keep(fact, old_fields.get(key))
        old_configs = _configs(old.get("configurations"))
        for scope, config in _configs(holder["configurations"]).items():
            for key, fact in config.items():
                if key not in {"name", "condition"}:
                    keep(fact, old_configs.get(scope, {}).get(key))
    return derived


def _settle_derived(record: dict, derived: Mapping[int, list], documents: set[str]) -> None:
    """Check each kept derivation where its fact now stands. A calculated fact cites its inputs'
    sources and none for the whole document; one whose derivation no longer holds is a stated
    fact again, with the sources it was read with.
    """
    repoint(record)
    for _, path, fact in _derived_facts(record):
        if id(fact) not in derived or not fact.get("derivation"):
            continue
        read_with = derived[id(fact)]
        inputs = [
            s
            for p in fact["derivation"].get("inputs") or []
            if isinstance(p, str) and _resolves(record, p)
            for s in derivation_pointer(record, p).get("source_ids") or []
        ]
        own = [s for s in read_with if s not in documents]
        fact["source_ids"] = list(dict.fromkeys([*own, *inputs]))
        if check_derivation(record, fact, path):
            fact.pop("value_origin", None)
            fact.pop("derivation", None)
            fact["source_ids"] = read_with


def _resolves(record: Mapping[str, Any], path: str) -> bool:
    try:
        derivation_pointer(record, path)
    except (ValueError, KeyError, IndexError, TypeError):
        return False
    return True


def _derived_facts(record: Mapping[str, Any]):
    """Every fact that carries a derivation, with the pointer of the scope it is stated in."""
    holders = [("", record), *((f"/revisions/{i}", r) for i, r in enumerate(record["revisions"]))]
    for prefix, holder in holders:
        for key, fact in (holder.get("fields") or {}).items():
            yield prefix, f"{prefix}/fields/{key}", fact
        for index, config in enumerate(holder.get("configurations") or []):
            for key, fact in config.items():
                yield prefix, f"{prefix}/configurations/{index}/{key}", fact


def repoint(record: dict) -> None:
    """Point each derivation input that no longer resolves at the same fact where it now is:
    a revision's own, or the common one.
    """
    for prefix, _, fact in _derived_facts(record):
        derivation = fact.get("derivation") if isinstance(fact, dict) else None
        if not isinstance(derivation, dict) or not isinstance(derivation.get("inputs"), list):
            continue
        inputs = []
        for path in derivation["inputs"]:
            if isinstance(path, str) and not _resolves(record, path):
                rest = re.sub(r"^/revisions/[^/]+", "", path)
                path = next((p for p in (prefix + rest, rest) if _resolves(record, p)), path)
            inputs.append(path)
        derivation["inputs"] = inputs


_CONFLICT = re.compile(r"(?:\$\.)?(?:revisions\[(\d+)\]\.)?(?:fields\.)?([a-z_]+)")


def unsettled_conflicts(category: str, record: Mapping[str, Any], params: Sequence[Mapping]):
    """The optional conflicts of a reconciled record that no longer name what they dispute,
    given each infobox's `params`: a revision's fact that is now common, a common fact that is
    now one revision's, or a value sharing its row with facts the conflict does not dispute.
    """
    found = []
    paths = row_paths(category)
    for conflict in record.get("source_conflicts") or []:
        named = _CONFLICT.fullmatch(conflict.get("field") or "")
        if conflict.get("severity") != "optional" or named is None:
            continue
        index, key = named.groups()
        row = _owners(category).get("fields." + key)
        own = [p for i, p in enumerate(params) if index is None or int(index) == i]
        moved = (
            key in record["fields"]
            if index is not None
            else any(key in r.get("fields", {}) for r in record["revisions"])
        )
        shared = (
            row is not None
            and len(set(paths[row]) - set(RIDES_ON.get((category, row), ()))) > 1
            and any(p.get(row) for p in own)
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
