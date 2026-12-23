"""Validate structured product records and generate infoboxes. A record contains product_id,
category, manufacturer, model, variant, hardware_revision, model_number, aliases, fields,
configurations and sources. Facts hold values, units and source_ids. Sources identify URLs,
checked_at, locators, applicable model/revision and kind. Key facts require source IDs.
Report source revision conflicts instead of merging them.

A model with several hardware revisions is one record: `fields` and `configurations` hold what
every revision shares, each `revisions[]` item holds what that revision alone has, and
every revision gets its own complete infobox (`infoboxes`, in revision order).
"""

from __future__ import annotations

import re
from copy import deepcopy

from app.core.errors import issue as _issue
from app.core.hashing import spaced_digest
from app.core.versions import PRODUCT_SCHEMA_VERSION
from app.products.contract import shape_errors
from app.products.derivation import check_derivation
from app.products.facts import check_fact, check_sources
from app.products.infobox import conditional_infobox_fields, rendered_infobox
from app.products.infobox import template_params as _template_params
from app.products.memory import SKU_CATEGORIES
from app.products.normalize import identity_key
from app.products.revision_boxes import (
    REVISION_PARAM,
    revision_key,
    revision_skus,
    stored_hardware_revision,
)
from app.products.schema import CATEGORIES, IDENTITY
from app.products.values import ValueProblem, number_text, render, wiki_safe

_TOP_LEVEL = set(IDENTITY) | {
    "fields",
    "configurations",
    "sources",
    "notes",
    "skus",
    "schema_version",
    "document_status",
    "revisions",
    "source_conflicts",
}
# Conflicting model-defining facts must never be downgraded by client metadata.
CORE_FIELDS = {
    "cpu": {"socket", "cores", "threads"},
    "gpu": {"chipset_vendor", "chipset", "memory_size", "memory_type"},
    "ssd": {"capacity", "form_factor", "interface", "protocol"},
    "hdd": {"capacity", "form_factor", "interface"},
    "ram": {"memory_type", "capacity", "capacity_gb", "speed", "speed_mts"},
    "motherboard": {"socket", "chipset", "form_factor", "memory_type"},
    "modt": {"processor", "form_factor", "memory_type"},
    "psu": {"rated_output", "form_factor"},
    "case": {"dimensions", "motherboard_support"},
    "cpu_cooler": {"cooling_type", "sockets"},
    "fan": {"size", "thickness"},
    "accessory": {"accessory_type", "interface"},
}


def _optional_conflict_target(record: dict, conflict: dict):
    """Resolve explicit optional conflicts; legacy/unknown paths remain blocking."""
    if conflict.get("severity") != "optional":
        return None
    path = conflict["field"].removeprefix("$.")
    if not path.startswith(("fields.", "revisions[", "configurations[")):
        path = "fields." + path
    match = re.fullmatch(r"(?:(revisions|configurations)\[(\d+)\]\.)?(fields\.)?([a-z_]+)", path)
    if not match:
        return None
    container, index, fields, key = match.groups()
    category = record["category"]
    if key in CORE_FIELDS.get(category, set()):
        return None
    specs = (
        CATEGORIES[category].get("configurations", {})
        if container == "configurations"
        else CATEGORIES[category]["fields"]
    )
    if key not in specs:
        return None
    target = record
    if container:
        values = target.get(container, [])
        if int(index) >= len(values):
            return None
        target = values[int(index)]
    if fields or not container:
        target = target.setdefault("fields", {})
    return target, key


# Aliases that can refer to multiple products and cannot establish a model alone.
AMBIGUOUS_ALIASES = frozenset({"통구리", "폼디", "엣지", "엣지와이파이", "트리니티"})


def _scopes(record: dict) -> list[tuple[dict, list]]:
    """Every (fields, configurations) pair a record states: the common one, then each
    revision's own.
    """
    return [
        (record["fields"], record["configurations"]),
        *[(r.get("fields", {}), r.get("configurations", [])) for r in record["revisions"]],
    ]


def _render_scope(
    scope, *, schema, sources, errors, unmapped, changes, root, prefix, label, pointer, strict
):
    """Check and render one scope's facts: the record's common facts, or one revision's.

    `scope` is the record as that scope sees it, for the model, hardware revision and
    variant a source must apply to. Returns the valid facts, the valid configurations and
    each fact's display text. `prefix` is the JSON path of the revision ("" for common),
    `pointer` its JSON pointer and `label` how its facts are named in `unmapped` and `changes`.
    """

    def at(issue):
        return {**issue, "path": prefix + issue.get("path", "$")[1:]} if prefix else issue

    def render_fact(name, spec, value):
        if value is None:
            return None
        if spec.get("unit") and "state" not in value and "unit" not in value:
            value["unit"] = spec["unit"]
        if spec["kind"] == "list":
            for item in value.get("items", []):
                if isinstance(item, dict) and spec["item"].get("unit") and "state" not in item:
                    item.setdefault("unit", spec["item"]["unit"])
        errors.extend(
            at(i) for i in check_fact(name, spec, value, sources, scope, revision_names=strict)
        )
        try:
            text = render(spec, value)
            for number_key in ("size", "max_thickness") if spec["kind"] == "mount" else ():
                if number_key in value:
                    number_text(value[number_key])
            issue = check_derivation(
                root,
                value,
                pointer + "/" + name.replace(".", "/").replace("[", "/").replace("]", ""),
            )
            if issue:
                errors.append(issue)
            return text
        except (ValueProblem, KeyError, TypeError, ArithmeticError) as exc:
            errors.append(
                at(_issue("bad_value", str(exc), field=name, path="$." + name, expected=spec))
            )
            return None

    valid_fields, valid_configs, rendered_fields = {}, [], {}
    for name, spec in schema["fields"].items():
        value = scope["fields"].get(name)
        text = render_fact("fields." + name, spec, value)
        if text is None:
            continue
        valid_fields[name] = value
        rendered_fields[name] = text
        if not spec.get("param"):
            unmapped.append(
                {"field": label + name, "rendered": text, "reason": "틀에 해당 칸이 없음"}
            )
        else:
            safe = wiki_safe(text)
            if safe != text:
                changes.append(
                    {
                        "field": label + name,
                        "change": "위키 문법 문자 이스케이프",
                        "before": text,
                        "after": safe,
                    }
                )
    for index, config in enumerate(scope["configurations"]):
        valid = {"name": config["name"], "condition": config.get("condition", "")}
        for key, spec in schema.get("configurations", {}).items():
            text = render_fact(f"configurations[{index}].{key}", spec, config.get(key))
            if text is not None:
                valid[key] = config[key]
                if not spec.get("param"):
                    unmapped.append(
                        {
                            "field": f"{label}configurations[{index}].{key}",
                            "rendered": text,
                            "reason": "틀에 해당 칸이 없음",
                        }
                    )
        valid_configs.append(valid)
    return valid_fields, valid_configs, rendered_fields


def sku_scope(record: dict, sku: dict) -> dict:
    """The model scope a SKU's sources must apply to: its hardware revision, and the variant
    its color or option names.
    """
    return {
        **record,
        "hardware_revision": sku.get("hardware_revision", record["hardware_revision"]),
        "variant": sku.get("variant") or sku.get("color") or sku.get("option") or record["variant"],
    }


def _revision_scope(revision: dict) -> dict:
    """The model scope a revision's own facts are checked in. An older revision may be
    scoped by a variant instead of a hardware revision.
    """
    variant = revision.get("variant")
    return {
        "hardware_revision": revision.get("hardware_revision")
        or (None if variant else revision["name"]),
        "variant": variant,
    }


def _revision_errors(record: dict, key=identity_key) -> list[dict]:
    """What makes a set of revisions ambiguous whatever page holds them: a revision container
    with an identity of its own, or two revisions with one name or one scope, names compared
    by `key`.
    """
    errors = []
    if record["revisions"] and (record["hardware_revision"] or record["variant"]):
        errors.append(
            _issue(
                "revision_container_identity",
                "여러 버전의 문서는 루트 revision/variant를 비우고 버전별로 기록합니다.",
                path="$.hardware_revision",
            )
        )
    names, scopes = set(), set()
    for index, revision in enumerate(record["revisions"]):
        scope = _revision_scope(revision)
        name = key(revision["name"].strip())
        found = (key(scope["hardware_revision"] or ""), key(scope["variant"] or ""))
        if name in names or found in scopes:
            errors.append(
                _issue(
                    "duplicate_revision",
                    "버전 이름과 적용 범위는 각각 고유해야 합니다.",
                    path=f"$.revisions[{index}]",
                )
            )
        names.add(name)
        scopes.add(found)
    return errors


def revision_infobox_errors(record: dict) -> list[dict]:
    """What a record must also satisfy to be written as one infobox per hardware revision:
    each revision names its own hardware revision and no variant, its `버전` label and its
    hardware revision differ from every other's, a fact is stated either for every revision
    or for one, and a SKU names a revision the record has. An older page with one infobox
    keeps its revisions beside it and is not held to these.
    """
    errors = []
    names, keys = set(), set()
    common_configs = {(c["name"], c.get("condition", "")) for c in record["configurations"]}
    for index, revision in enumerate(record["revisions"]):
        path = f"$.revisions[{index}]"
        name_key, key = (
            revision_key(revision["name"]),
            revision_key(stored_hardware_revision(revision)),
        )
        if revision.get("variant"):
            errors.append(
                _issue(
                    "bad_value",
                    "버전별 인포박스의 버전에는 variant를 두지 않습니다. 색상, 옵션은 SKU로 기록하세요.",
                    path=path + ".variant",
                )
            )
        if not key or not name_key:
            errors.append(
                _issue(
                    "bad_value",
                    "버전 이름과 하드웨어 버전은 비어 있지 않은 이름이어야 합니다.",
                    path=path + (".hardware_revision" if not key else ".name"),
                )
            )
        elif name_key in names or key in keys:
            errors.append(
                _issue(
                    "duplicate_revision",
                    "버전 이름과 하드웨어 버전은 각각 고유해야 합니다.",
                    path=path,
                )
            )
        names.add(name_key)
        keys.add(key)
        errors.extend(
            _issue(
                "revision_field_in_common",
                "모든 버전에 공통인 사양을 한 버전에도 적을 수 없습니다. 공통 사양은 한 번만 기록하세요.",
                field=name,
                path=f"{path}.fields.{name}",
            )
            for name in revision.get("fields", {})
            if name in record["fields"]
        )
        errors.extend(
            _issue(
                "revision_field_in_common",
                "모든 버전에 공통인 구성을 한 버전에도 적을 수 없습니다.",
                field=config["name"],
                path=f"{path}.configurations[{position}]",
            )
            for position, config in enumerate(revision.get("configurations", []))
            if (config["name"], config.get("condition", "")) in common_configs
        )
    errors.extend(
        _issue(
            "unknown_sku_revision",
            "SKU의 하드웨어 버전이 revisions에 없습니다. 색상, 옵션은 SKU로 두고 버전은 revisions에 먼저 추가하세요.",
            path=f"$.skus[{index}].hardware_revision",
        )
        for index, sku in enumerate(record["skus"])
        if record["revisions"]
        and revision_key(sku.get("hardware_revision") or "")
        and revision_key(sku["hardware_revision"]) not in keys
    )
    return errors


def _drop_sku_stated_fields(record: dict) -> None:
    """An SSD family's SKUs are its capacity, speed, endurance and heatsink where every SKU
    states them: a family fact beside them (a scalar, a set, an unknown) is not kept, so
    the summary added after validation is the only one. A spec some SKU leaves out keeps
    the family fact as written.
    """
    from app.products.memory import ssd_sku_stated_fields

    fields = record["fields"] if isinstance(record["fields"], dict) else {}
    for key in ssd_sku_stated_fields(record["skus"]):
        fields.pop(key, None)


def normalize_record(record: dict, *, revision_infoboxes: bool = False) -> dict:
    """Shape errors are data, never unhandled exceptions. Unknown facts are retained.

    With `revision_infoboxes` the record is held to the rules of a page with one infobox per
    hardware revision as well (`revision_infobox_errors`).
    """
    original = deepcopy(record)
    category = record.get("category") if isinstance(record, dict) else None
    result = {
        "product_id": record.get("product_id") if isinstance(record, dict) else None,
        "category": category,
        "template": None,
        "ok": False,
        "infobox_fields": {},
        "infoboxes": [],
        "errors": [],
        "warnings": [],
        "missing_fields": [],
        "unsupported_fields": [],
        "unmapped_facts": [],
        "normalization_changes": [],
        "normalized_record": original,
    }
    if not isinstance(category, str) or category not in CATEGORIES:
        nested = isinstance(record, dict) and "identity" in record
        result["errors"] = [
            _issue(
                "invalid_category",
                "category는 최상위에 필요합니다. identity 하위 객체를 사용하지 마세요."
                if nested
                else "category가 누락되었거나 지원하지 않는 값입니다.",
                path="$.category",
                expected=list(CATEGORIES),
                actual=category,
            )
        ]
        return result
    result["template"] = CATEGORIES[category]["template"]
    result["unsupported_fields"] = sorted(k for k in record if k not in _TOP_LEVEL)
    if isinstance(record.get("fields"), dict):
        result["unsupported_fields"] += sorted(
            "fields." + k for k in record["fields"] if k not in CATEGORIES[category]["fields"]
        )
    result["errors"] = shape_errors(record, category)
    if result["errors"]:
        return result
    record = deepcopy(record)
    for source in record.get("sources", []):
        alternate = source.get("alternate_read")
        if source.get("read_status") == "failed" and alternate and alternate["evidence"].strip():
            source["failed_read_status"] = "failed"
            source["read_status"] = "client_reported"
            source["read_method"] = alternate["method"]
    for key, default in {
        "fields": {},
        "configurations": [],
        "sources": [],
        "aliases": [],
        "skus": [],
        "variant": None,
        "hardware_revision": None,
        "model_number": None,
        "revisions": [],
        "source_conflicts": [],
    }.items():
        record.setdefault(key, default)
    record.setdefault("schema_version", PRODUCT_SCHEMA_VERSION)
    if category == "ssd" and record["skus"] and not record["revisions"]:
        _drop_sku_stated_fields(record)
    # An older page with one infobox checks its revisions on a copy and keeps them as written.
    written = None if revision_infoboxes else deepcopy(record["revisions"])
    # Compact text lists share the enclosing fact's explicit source_ids. Do not
    # infer provenance from unrelated sources or weaken major-fact validation.
    for values, specs in [
        *[(fields, CATEGORIES[category]["fields"]) for fields, _ in _scopes(record)],
        *[
            (c, CATEGORIES[category].get("configurations", {}))
            for _, configurations in _scopes(record)
            for c in configurations
        ],
    ]:
        for name, spec in specs.items():
            fact = values.get(name)
            if (
                spec["kind"] == "list"
                and spec["item"]["kind"] == "text"
                and isinstance(fact, dict)
                and "items" in fact
            ):
                fact["items"] = [
                    {"value": item} if isinstance(item, str) else item
                    for item in fact.get("items", [])
                ]
    result["normalized_record"] = record
    schema = CATEGORIES[category]
    # Keep disputed values for RAG but exclude them from asserted/rendered facts.
    optional_conflicts = set()
    for index, conflict in enumerate(record["source_conflicts"]):
        resolved = _optional_conflict_target(record, conflict)
        if resolved is not None:
            target, key = resolved
            previous = target.pop(key, None)
            if previous is not None:
                alternatives = conflict.setdefault("alternatives", [])
                if previous not in alternatives:
                    alternatives.append(deepcopy(previous))
            optional_conflicts.add(index)
            if written is not None and (
                kept := _optional_conflict_target({**record, "revisions": written}, conflict)
            ):
                kept[0].pop(kept[1], None)
    configs = record["configurations"]

    # Canonicalize default units for all supported inputs before checking derivations.
    def unit_defaults(value, spec):
        if not isinstance(value, dict) or value.get("state"):
            return
        if spec.get("unit"):
            value.setdefault("unit", spec["unit"])
        if spec["kind"] == "list":
            for item in value.get("items", []):
                unit_defaults(item, spec["item"])

    for fields, scope_configs in _scopes(record):
        for name, spec in schema["fields"].items():
            unit_defaults(fields.get(name), spec)
        for config in scope_configs:
            for name, spec in schema.get("configurations", {}).items():
                unit_defaults(config.get(name), spec)
    sources, errors = check_sources(record)
    warnings, changes, unmapped = [], [], []
    unsupported = sorted(key for key in record if key not in _TOP_LEVEL)
    unsupported += sorted(
        f"fields.{key}" for key in record["fields"] if key not in schema["fields"]
    )
    for index, config in enumerate(configs):
        unsupported += [
            f"configurations[{index}].{key}"
            for key in config
            if key not in {"name", "condition", *schema.get("configurations", {})}
        ]
    for index, revision in enumerate(record["revisions"]):
        unsupported += sorted(
            f"revisions[{index}].fields.{key}"
            for key in revision.get("fields", {})
            if key not in schema["fields"]
        )
        for position, config in enumerate(revision.get("configurations", [])):
            unsupported += [
                f"revisions[{index}].configurations[{position}].{key}"
                for key in config
                if key not in {"name", "condition", *schema.get("configurations", {})}
            ]
    warnings.extend(
        _issue(
            "unsupported_field",
            "지원되지 않는 사실을 원문과 함께 보존했습니다.",
            path="$." + key,
            field=key,
        )
        for key in unsupported
    )
    for alias in record["aliases"]:
        if alias.strip() in AMBIGUOUS_ALIASES:
            warnings.append(
                _issue("ambiguous_alias", f"'{alias}'만으로는 모델을 확정할 수 없음", alias=alias)
            )
    identity_name = wiki_safe(
        " ".join(
            p
            for p in (
                record["manufacturer"],
                record["model"],
                record["hardware_revision"],
                record["variant"],
            )
            if p
        )
    )
    # Common facts are checked once against the record; each revision's own facts against
    # that revision, so a source for one revision cannot back a fact of another.
    valid_fields, valid_configs, rendered_fields = _render_scope(
        record,
        schema=schema,
        sources=sources,
        errors=errors,
        unmapped=unmapped,
        changes=changes,
        root=record,
        prefix="",
        label="",
        pointer="",
        strict=revision_infoboxes,
    )
    if category == "ssd" and record["skus"]:
        if record["revisions"]:
            errors.append(
                _issue(
                    "bad_value",
                    "SSD SKU는 리비전별 인포박스가 없는 문서에만 둡니다. 리비전이 있으면 용량별 사양을 각 리비전의 fields에 적으세요.",
                    path="$.skus",
                )
            )
        else:
            from app.products.memory import ssd_summary

            # The family facts the SKUs state, each SKU already checked in its own scope.
            # The normalized record carries them too: the document pipeline projects it.
            summary = ssd_summary(record["skus"])
            valid_fields.update(summary)
            record["fields"].update(deepcopy(summary))
    for index, sku in enumerate(record["skus"]):
        errors.extend(
            check_fact(
                f"skus[{index}]",
                {"major": True, "kind": "text"},
                sku,
                sources,
                sku_scope(record, sku),
                revision_names=revision_infoboxes,
            )
        )
        if category == "ram":
            speeds = sku.get("speed_mts", [])
            if not isinstance(speeds, list) or any(
                isinstance(v, bool) or not isinstance(v, int | float) for v in speeds
            ):
                errors.append(
                    _issue(
                        "bad_value",
                        "speed_mts는 숫자 목록이어야 합니다.",
                        path=f"$.skus[{index}].speed_mts",
                    )
                )
            for key in ("capacity_gb", "voltage_v"):
                if key in sku:
                    try:
                        number_text(sku[key])
                    except ValueProblem as exc:
                        errors.append(_issue("bad_value", str(exc), path=f"$.skus[{index}].{key}"))
    # A page with one infobox per revision cannot tell Rev. A and A apart; an older page can.
    errors.extend(_revision_errors(record, revision_key if revision_infoboxes else identity_key))
    if revision_infoboxes:
        errors.extend(revision_infobox_errors(record))
    revision_scopes = []
    for index, revision in enumerate(record["revisions"]):
        scope = {
            **record,
            **_revision_scope(revision),
            "fields": revision.get("fields", {}),
            "configurations": revision.get("configurations", []),
            "revisions": [],
            "source_conflicts": [],
            "skus": [],
        }
        revision_scopes.append(
            _render_scope(
                scope,
                schema=schema,
                sources=sources,
                errors=errors,
                unmapped=unmapped,
                changes=changes,
                root=record,
                prefix=f"$.revisions[{index}]",
                label=f"revisions[{index}].",
                pointer=f"/revisions/{index}",
                strict=revision_infoboxes,
            )
        )

    def build_infobox(own_fields, own_configs, own_rendered, revision=None):
        """One complete infobox: the common facts plus a revision's own."""
        infobox = {"이름": identity_name}
        if revision is not None:
            infobox[REVISION_PARAM] = wiki_safe(revision["name"])
        if "제조사" in _template_params(category):
            infobox["제조사"] = wiki_safe(record["manufacturer"])
        shown = {**rendered_fields, **own_rendered}
        infobox.update(
            {param: wiki_safe(text) for param, text in rendered_infobox(category, shown).items()}
        )
        if category in SKU_CATEGORIES and not errors:
            from app.products.memory import infobox_fields

            merged = {
                **record,
                "fields": {**record["fields"], **(revision or {}).get("fields", {})},
                "skus": record["skus"]
                if revision is None
                else revision_skus(record["skus"], stored_hardware_revision(revision)),
            }
            infobox.update({key: wiki_safe(value) for key, value in infobox_fields(merged).items()})
        for param, text in conditional_infobox_fields(
            category, {**valid_fields, **own_fields}, [*valid_configs, *own_configs]
        ).items():
            infobox[param] = wiki_safe(text)
        return infobox

    # An older page's one infobox shows the common facts beside its revisions, as on main.
    common = build_infobox({}, [], {})
    infoboxes = [common]
    if record["revisions"]:
        infoboxes = [
            build_infobox(fields, configs, rendered, revision)
            for revision, (fields, configs, rendered) in zip(
                record["revisions"], revision_scopes, strict=True
            )
        ]
    if written is not None:
        record["revisions"] = written
    if not errors:
        from app.products.projection import PARAMETER, infobox_projection

        status = record.get("document_status", "production")
        for infobox in (*infoboxes, common):
            infobox["문서 상태"] = status

        def project(first, displays=None):
            first[PARAMETER] = infobox_projection(
                category,
                valid_fields,
                valid_configs,
                dict(first),
                status,
                sources=record.get("sources"),
                skus=record.get("skus"),
                revisions=record.get("revisions"),
                source_conflicts=record.get("source_conflicts"),
                identity={key: record.get(key) for key in IDENTITY},
                displays=displays,
            )

        if record["revisions"]:
            displays = [dict(infobox) for infobox in infoboxes]
            project(
                infoboxes[0],
                [
                    (stored_hardware_revision(r), d)
                    for r, d in zip(record["revisions"], displays, strict=True)
                ],
            )
        if not record["revisions"] or not revision_infoboxes:
            project(common)
    for index, conflict in enumerate(record["source_conflicts"]):
        (warnings if index in optional_conflicts else errors).append(
            _issue(
                "optional_spec_conflict"
                if index in optional_conflicts
                else "official_spec_conflict",
                conflict["details"],
                field=conflict["field"],
                source_ids=conflict["source_ids"],
                path="$.source_conflicts",
            )
        )
        for source_id in conflict["source_ids"]:
            if source_id not in sources:
                errors.append(
                    _issue(
                        "unknown_source",
                        f"출처 {source_id}가 sources에 없음",
                        path="$.source_conflicts",
                    )
                )
    infobox = infoboxes[0] if revision_infoboxes else common
    result.update(
        ok=not errors,
        infobox_fields=infobox,
        infoboxes=infoboxes,
        errors=errors,
        warnings=warnings,
        unsupported_fields=unsupported,
        unmapped_facts=unmapped,
        normalization_changes=changes,
        missing_fields=[
            p
            for p in _template_params(category)
            if p not in infobox and p not in {"사진", REVISION_PARAM}
        ],
        infobox_hash=infobox_hash(infobox),
    )
    return result


def infobox_hash(fields: dict[str, str]) -> str:
    return spaced_digest(fields)[:16]
