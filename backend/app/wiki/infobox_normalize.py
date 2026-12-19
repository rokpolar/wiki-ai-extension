"""Automatic server-side infobox normalization and `정규화 사양` projection for V2.

The model writes clean human-readable infobox rows guided by `get_wiki_template` hints.
Before saving, the server rewrites unambiguously normalizable values, parses every readable
row into typed facts, writes a fresh `정규화 사양` projection whose `display_hash` matches
the final visible infobox (so `sffwiki_rag` and `wiki_filter_extension` read `projection_valid=True`),
and reports unparsed rows as non-blocking `infobox_format_hint` warnings instead of refusing
the save.
"""

from __future__ import annotations

import re
from copy import deepcopy
from types import SimpleNamespace
from typing import Any

import mwparserfromhell

from app.products.format_contract import (
    lay_out,
    plain_markup,
    rewrite_normalizable,
    specs_for_param,
    suggested_values,
)
from app.products.infobox import (
    VOLUME_METHOD_LABELS,
    category_for_template,
    research_targets,
    template_params,
)
from app.products.memory import SKU_CATEGORIES, ssd_summary
from app.products.normalize import canonical_product_id
from app.products.projection import PARAMETER, infobox_projection, load_projection
from app.products.reconcile import bind, read_box, reconcile, ref_definitions
from app.products.revision_boxes import (
    BoxKind,
    page_boxes,
    scoped_source_ids,
    stored_hardware_revision,
)
from app.products.rows import parse_skus, plain, read_rows, states_same
from app.products.schema import CATEGORIES
from app.products.wiki_record import read as read_wiki_record
from app.wikitext.infobox import params_of

_VOLUME_METHODS = {label: method for method, label in VOLUME_METHOD_LABELS.items()}
_SYNTHETIC_SOURCE_ID = "wiki_infobox"
_SYNTHETIC_CHECKED_AT = "2026-01-01"

_COMPOSITE_HINTS: dict[tuple[str, str], dict[str, Any]] = {
    ("cpu", "코어/스레드"): {"format_hint": "예: 6 코어 / 12 스레드"},
    ("modt", "코어/스레드"): {"format_hint": "예: 6 코어 / 12 스레드"},
    ("cpu", "TDP"): {"unit": "W", "format_hint": "단일 값 (예: 65 W). PBP/MTP를 합치지 않음"},
    ("gpu", "메모리"): {"format_hint": "예: 16 GB GDDR6X"},
    ("gpu", "크기"): {
        "format_hint": "예: 길이 306.8 mm, 높이 130 mm, 두께 56 mm, 2.8슬롯",
    },
    ("gpu", "TDP"): {"unit": "W", "format_hint": "예: 보드 전력 200 W 또는 칩 TDP 180 W"},
    ("cpu_cooler", "높이"): {"unit": "mm", "format_hint": "예: 전체 47 mm 또는 47 mm"},
    ("ssd", "읽기/쓰기 속도"): {"format_hint": "예: 읽기 7450 MB/s / 쓰기 6900 MB/s"},
    ("case", "CPU 높이"): {
        "unit": "mm",
        "format_hint": "예: 기본: 최대 70 mm (구성이 여럿이면 ;로 구분)",
    },
    ("case", "GPU 크기"): {
        "unit": "mm",
        "format_hint": "예: 기본: 길이 325 mm, 두께 50 mm (구성이 여럿이면 ;로 구분)",
    },
}

_FORMAT_ERROR_CODES = frozenset(
    {
        "unparsed_infobox_value",
        "composite_value_unresolved",
        "configuration_scope_required",
        "unparsed_configuration",
        "invalid_skus",
        "core_spec_conflict",
        "configuration_spec_conflict",
    }
)


def _spec_hint(spec: dict[str, Any]) -> dict[str, Any]:
    kind = spec["kind"]
    hint: dict[str, Any] = {}
    if kind == "enum":
        hint["allowed_values"] = suggested_values(spec)
    elif kind == "bool":
        hint["allowed_values"] = ["예", "아니요", "해당 없음"]
    elif kind in {"quantity", "integer"}:
        unit = spec.get("unit") or ""
        if unit:
            hint["unit"] = unit
        larger = spec.get("larger_unit")
        if larger:
            hint["format_hint"] = (
                f"{unit} 또는 {larger[0]} 단위 포함 (예: 1000 {unit}, 2 {larger[0]})"
            )
        elif unit:
            hint["format_hint"] = f"단위 {unit} 포함"
    elif kind == "number_set":
        unit = spec.get("unit") or ""
        if unit:
            hint["unit"] = unit
        hint["format_hint"] = f"여러 값은 /로 구분 (예: 16 / 32 {unit})".strip()
    elif kind == "dimensions":
        unit = spec.get("unit") or "mm"
        axes = "×".join(spec["axes"])
        sample = " × ".join(str((i + 1) * 100) for i in range(len(spec["axes"])))
        hint["unit"] = unit
        hint["format_hint"] = f"축 명시 (예: {sample} {unit} ({axes}))"
    elif kind == "date":
        hint["format_hint"] = "예: 2025년 3월 또는 2025-03-15"
    elif kind == "price":
        hint["format_hint"] = "예: 199 USD (US, 2025-03)"
    elif kind == "warranty":
        hint["format_hint"] = "예: 3년 (글로벌)"
    elif kind == "list":
        item = spec.get("item") or {}
        if item.get("kind") == "enum":
            hint["allowed_values"] = suggested_values(item)
            hint["format_hint"] = "여러 값은 쉼표로 구분"
        elif item.get("kind") in {"quantity", "integer"}:
            unit = item.get("unit") or ""
            if unit:
                hint["unit"] = unit
            hint["format_hint"] = f"여러 값은 쉼표로 구분 (단위 {unit})".strip()
    return hint


def template_param_hints(category: str) -> dict[str, dict[str, Any]]:
    """Compact format hints per visible parameter for `get_wiki_template`."""
    if category not in CATEGORIES:
        return {}
    hints: dict[str, dict[str, Any]] = {}
    for param in template_params(category):
        if param in {"이름", "제조사", "사진", "정규화 사양", "SKU 사양", "문서 상태"}:
            continue
        if param == "버전":
            hints[param] = {"format_hint": "하드웨어 리비전이 둘 이상일 때만 입력 (예: Rev. B)"}
            continue
        if (category, param) in _COMPOSITE_HINTS:
            hints[param] = dict(_COMPOSITE_HINTS[(category, param)])
            continue
        specs = specs_for_param(category, param)
        if not specs:
            continue
        if len(specs) == 1:
            spec_hint = _spec_hint(specs[0])
            if spec_hint:
                hints[param] = spec_hint
            continue
        # Multi-spec params like SSD 용량/내구성 or RAM 용량/클럭 share a unit.
        sets = [s for s in specs if s["kind"] == "number_set"]
        singles = [s for s in specs if s["kind"] == "quantity"]
        if sets:
            unit = sets[0].get("unit") or ""
            entry: dict[str, Any] = {}
            if unit:
                entry["unit"] = unit
            if singles:
                entry["format_hint"] = f"단일 값 또는 / 구분 목록 (예: 1000 / 2000 {unit})".strip()
            else:
                entry["format_hint"] = f"여러 값은 /로 구분 (예: 16 / 32 {unit})".strip()
            hints[param] = entry
    return hints


def _product_nodes(code) -> list:
    return [t for t in code.filter_templates(recursive=False) if category_for_template(str(t.name))]


def _can_layout(node) -> bool:
    if not all(p.showkey and plain_markup(p.name) for p in node.params):
        return False
    names = [str(p.name).strip() for p in node.params]
    return len(names) == len(set(names))


def _derive_model(raw_name: str, maker: str) -> str:
    name = " ".join(str(raw_name or "").split())
    brand = " ".join(str(maker or "").split())
    if not name or not brand:
        return name
    stripped = re.sub(r"^" + re.escape(brand) + r"\s+", "", name, count=1, flags=re.IGNORECASE)
    return stripped.strip() or name


def _build_identity(
    category: str,
    first_params: dict[str, str],
    page_title: str,
    retained: dict[str, Any],
) -> dict[str, Any]:
    maker = plain(first_params.get("제조사", "")) or str(retained.get("manufacturer") or "").strip()
    raw_name = plain(first_params.get("이름", "")) or page_title
    model = str(retained.get("model") or "").strip() or _derive_model(raw_name, maker) or raw_name
    product_id = str(retained.get("product_id") or "").strip()
    if not product_id and maker and model:
        product_id = canonical_product_id(category, maker, model) or ""
    identity: dict[str, Any] = {}
    if product_id:
        identity["product_id"] = product_id
    if maker:
        identity["manufacturer"] = maker
    if model:
        identity["model"] = model
    for key in ("variant", "hardware_revision", "model_number"):
        if retained.get(key):
            identity[key] = retained[key]
    if retained.get("aliases"):
        identity["aliases"] = list(retained["aliases"])
    return identity


def _keep_retained_fields(
    category: str,
    params: dict[str, str],
    parsed_fields: dict[str, Any],
    retained_fields: dict[str, Any],
) -> dict[str, Any]:
    """Keep stored non-displayed facts and source_ids for unchanged rows; edited rows win."""
    shown = {name for name, value in params.items() if value and name != PARAMETER}
    row_fields = {
        path.removeprefix("fields.")
        for target in research_targets(category)
        if target["param"] in shown
        for path in target["record_paths"]
        if path.startswith("fields.")
    }
    kept = {
        key: deepcopy(fact)
        for key, fact in retained_fields.items()
        if isinstance(fact, dict) and (key in parsed_fields or key not in row_fields)
    }
    for key, fact in parsed_fields.items():
        if key not in kept:
            kept[key] = fact
        elif states_same(kept[key], fact):
            if kept[key].get("source_ids") and not fact.get("source_ids"):
                kept[key] = {**fact, "source_ids": list(kept[key]["source_ids"])}
            else:
                kept[key] = fact
        else:
            kept[key] = fact
    return kept


def _format_warnings(
    issues: list[dict[str, Any]],
    params_by_box: list[dict[str, str]],
) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    warnings: list[dict[str, Any]] = []
    merged_params: dict[str, str] = {}
    for params in params_by_box:
        for key, val in params.items():
            merged_params.setdefault(key, val)
    for item in issues:
        code = str(item.get("code") or "")
        if code not in _FORMAT_ERROR_CODES:
            continue
        param = str(item.get("field") or "")
        hint = str(item.get("message") or "").strip()
        dedup_key = (param, hint)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        entry: dict[str, Any] = {
            "code": "infobox_format_hint",
            "message": (
                f"인포박스 '{param}' 값을 구조화하지 못해 원문으로 저장했습니다. {hint}"
                if param
                else f"인포박스 일부 값을 구조화하지 못해 원문으로 저장했습니다. {hint}"
            ),
        }
        if param:
            entry["field"] = param
            raw = merged_params.get(param, "")
            if raw:
                entry["raw_value"] = raw
        warnings.append(entry)
    return warnings


def _ensure_fallback_sources(
    reconciled: dict[str, Any],
    sources: list[dict[str, Any]],
    model: str,
) -> list[dict[str, Any]]:
    """Attach a deterministic wiki-infobox source to unsourced facts so multi-revision
    `normalize_record(..., revision_infoboxes=True)` passes `_trusted()` without V1 source JSON.
    """
    existing_ids = {s.get("source_id") for s in sources if isinstance(s, dict)}
    used_fallback = False

    def tag_fact(fact: Any) -> None:
        nonlocal used_fallback
        if not isinstance(fact, dict) or fact.get("state") == "unknown":
            return
        if not fact.get("source_ids"):
            fact["source_ids"] = [_SYNTHETIC_SOURCE_ID]
            used_fallback = True

    def tag_scope(holder: dict[str, Any]) -> None:
        for fact in (holder.get("fields") or {}).values():
            tag_fact(fact)
        for config in holder.get("configurations") or []:
            if isinstance(config, dict):
                for key, fact in config.items():
                    if key not in {"name", "condition"}:
                        tag_fact(fact)

    tag_scope(reconciled)
    for rev in reconciled.get("revisions") or []:
        if isinstance(rev, dict):
            tag_scope(rev)
    for sku in reconciled.get("skus") or []:
        if isinstance(sku, dict) and not sku.get("source_ids"):
            sku["source_ids"] = [_SYNTHETIC_SOURCE_ID]
            used_fallback = True

    out_sources = deepcopy(sources)
    if used_fallback and _SYNTHETIC_SOURCE_ID not in existing_ids:
        out_sources.append(
            {
                "source_id": _SYNTHETIC_SOURCE_ID,
                "kind": "user_provided",
                "evidence": "SFFWiki infobox",
                "locator": "infobox",
                "checked_at": _SYNTHETIC_CHECKED_AT,
                "applies_to": {"model": model or "unknown"},
            }
        )
    return out_sources


def _read_retained(old: str, category: str) -> dict[str, Any]:
    empty: dict[str, Any] = {
        "identity": {},
        "sources": [],
        "fields": {},
        "skus": [],
        "revisions": [],
        "source_conflicts": [],
        "document_status": "production",
        "valid_record": None,
    }
    if not old:
        return empty
    old_page = page_boxes(old)
    if (
        old_page.kind not in {BoxKind.SINGLE, BoxKind.REVISIONS}
        or old_page.category != category
        or old_page.first is None
    ):
        return empty
    raw_proj = load_projection(old_page.first.params.get(PARAMETER), {})
    data = raw_proj if isinstance(raw_proj, dict) else {}
    observed = read_wiki_record(
        SimpleNamespace(wikitext=old, revision_id=None), {"category": category}
    )
    record = observed["record"]
    return {
        "identity": deepcopy(data.get("identity"))
        if isinstance(data.get("identity"), dict)
        else {},
        "sources": deepcopy(data.get("sources")) if isinstance(data.get("sources"), list) else [],
        "fields": deepcopy(record.get("fields") or {}),
        "skus": deepcopy(record.get("skus") or []),
        "revisions": deepcopy(record.get("revisions") or []),
        "source_conflicts": deepcopy(record.get("source_conflicts") or []),
        "document_status": str(data.get("document_status") or "production"),
        "valid_record": deepcopy(record) if observed["projection_valid"] else None,
    }


def normalize_product_infoboxes(
    wikitext: str,
    *,
    old: str = "",
    page_title: str = "",
    mode: str = "full",
) -> dict[str, Any]:
    """Normalize product infobox formatting and regenerate `정규화 사양` best-effort.

    Never raises or blocks saving on unparseable rows: parseable rows become typed facts in
    `정규화 사양` with a matching `display_hash`, and unparseable rows come back as
    `infobox_format_hint` warnings.
    """
    page = page_boxes(wikitext)
    if page.kind not in {BoxKind.SINGLE, BoxKind.REVISIONS} or not page.category:
        return {
            "wikitext": wikitext,
            "projection_updated": False,
            "normalized_fields": [],
            "warnings": [],
        }
    category = page.category

    # Prose-only edits never touch the infobox.
    if mode in {"section_replace", "section_append"}:
        return {
            "wikitext": wikitext,
            "projection_updated": False,
            "normalized_fields": [],
            "warnings": [],
        }

    retained = _read_retained(old, category)
    code = mwparserfromhell.parse(wikitext)
    nodes = _product_nodes(code)
    if not nodes:
        return {
            "wikitext": wikitext,
            "projection_updated": False,
            "normalized_fields": [],
            "warnings": [],
        }

    # 1. Auto-format unambiguously normalizable visible values on full saves.
    normalized_fields: list[dict[str, str]] = []
    if mode == "full":
        for node in nodes:
            for change in rewrite_normalizable(node, category):
                normalized_fields.append(
                    {
                        "field": change["param"],
                        "before": change["before"],
                        "after": change["after"],
                    }
                )

    first_params = params_of(nodes[0], keep_empty=False)
    identity = _build_identity(category, first_params, page_title, retained["identity"])
    doc_status = first_params.get("문서 상태") or retained["document_status"] or "production"

    # 2. Parse visible rows into typed facts and build `정규화 사양`.
    all_issues: list[dict[str, Any]] = []
    params_list = [params_of(node, keep_empty=False) for node in nodes]

    if page.kind is BoxKind.SINGLE:
        node = nodes[0]
        params = params_list[0]
        row_errors: list[dict[str, Any]] = []
        row_questions: list[dict[str, Any]] = []
        row_warnings: list[dict[str, Any]] = []
        fields, configs, _ = read_rows(
            node,
            category,
            params,
            retained["sources"],
            [],
            row_errors,
            row_questions,
            row_warnings,
        )
        volume = fields.get("volume")
        if (
            category == "case"
            and isinstance(volume, dict)
            and volume.get("condition") in _VOLUME_METHODS
        ):
            fields["volume_method"] = {"value": _VOLUME_METHODS[volume.pop("condition")]}
        merged_fields = _keep_retained_fields(category, params, fields, retained["fields"])
        skus = (
            parse_skus(params, retained["sources"], deepcopy(retained["skus"]), row_errors)
            if category in SKU_CATEGORIES
            else deepcopy(retained["skus"])
        )
        if category == "ssd" and skus and not retained["revisions"]:
            for key, fact in ssd_summary(skus).items():
                merged_fields.setdefault(key, fact)
        all_issues.extend(row_errors)
        all_issues.extend(row_questions)

        shown = {k: v for k, v in params.items() if k != PARAMETER}
        projection_text = infobox_projection(
            category,
            merged_fields,
            list(configs.values()),
            shown,
            document_status=doc_status,
            sources=retained["sources"],
            skus=skus,
            revisions=retained["revisions"],
            identity=identity,
            source_conflicts=retained["source_conflicts"] or None,
        )
        node.add(PARAMETER, projection_text)
        if mode == "full" and _can_layout(node):
            lay_out(node, category)
    else:
        # Multi-revision page: read every box, reconcile common vs per-revision facts.
        refreshed = page_boxes(str(code))
        if refreshed.kind is not BoxKind.REVISIONS or len(refreshed.boxes) != len(nodes):
            return {
                "wikitext": str(code),
                "projection_updated": False,
                "normalized_fields": normalized_fields,
                "warnings": [],
            }
        hardware = bind(refreshed.boxes, retained["valid_record"])
        definitions = ref_definitions(str(code))
        reads = [
            read_box(category, box, rev, retained["sources"], definitions)
            for box, rev in zip(refreshed.boxes, hardware, strict=True)
        ]
        for box_read in reads:
            all_issues.extend(box_read.errors)
            all_issues.extend(box_read.questions)
        reconciled = reconcile(
            category,
            reads,
            retained["valid_record"],
            scoped=scoped_source_ids(retained["sources"]),
        )
        sources = _ensure_fallback_sources(
            reconciled,
            retained["sources"],
            str(identity.get("model") or page_title),
        )
        shown_list = [{k: v for k, v in p.items() if k != PARAMETER} for p in params_list]
        displays = [
            (stored_hardware_revision(rev), shown)
            for rev, shown in zip(reconciled["revisions"], shown_list, strict=True)
        ]
        projection_text = infobox_projection(
            category,
            reconciled["fields"],
            reconciled["configurations"],
            shown_list[0],
            document_status=doc_status,
            sources=sources,
            skus=reconciled["skus"],
            revisions=reconciled["revisions"],
            identity=identity,
            source_conflicts=reconciled.get("source_conflicts") or None,
            displays=displays,
        )
        nodes[0].add(PARAMETER, projection_text)
        for extra in nodes[1:]:
            if extra.has(PARAMETER):
                extra.remove(PARAMETER)
        if mode == "full":
            for node in nodes:
                if _can_layout(node):
                    lay_out(node, category)

    warnings = _format_warnings(all_issues, params_list)
    if normalized_fields:
        warnings.append(
            {
                "code": "infobox_auto_formatted",
                "message": "인포박스 표기를 표준 형식으로 자동 정리했습니다.",
                "items": [item["field"] for item in normalized_fields],
            }
        )
    return {
        "wikitext": str(code),
        "projection_updated": True,
        "normalized_fields": normalized_fields,
        "warnings": warnings,
    }
