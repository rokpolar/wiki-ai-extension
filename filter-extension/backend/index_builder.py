"""부품군별 인덱스(제품 레코드 + 패싯)를 빌드/캐시한다."""

from __future__ import annotations

import time

from cache import cache_delete, cache_get, cache_set
from config import settings
from facets import (
    NAME_PARAMS,
    _candidate_fields,
    build_field_plan,
    compute_facets,
    find_image_field,
    item_attributes,
)
from mediawiki_read import (
    build_page_url,
    fetch_wikitext_batch,
    get_template_data,
    get_template_redirect_names,
    list_all_template_names,
    list_pages_using_template,
    normalize_filename,
    resolve_thumb_urls,
)
from normalize import clean_text
from product_specs import CONFIG_FIELDS, is_public_product, normalize_product
from memory_specs import SKU_FIELDS, enrich_fields, sku_attributes
from overrides_loader import load_override
from template_parse import parse_template_fields

_GROUPS_KEY = "filter:v3:groups"


def _group_key(template: str) -> str:
    return f"filter:v3:group:{template}"


# ---------------------------------------------------------------------------
# 부품군 목록
# ---------------------------------------------------------------------------


def _has_image_param(td: dict | None) -> bool:
    return find_image_field(td, set()) is not None


def list_part_groups(force: bool = False) -> list[dict]:
    """부품군(틀) 목록을 반환한다. 캐시 우선."""
    if not force:
        cached = cache_get(_GROUPS_KEY)
        if cached:
            return cached["groups"]

    allow = settings.allowlist
    deny = settings.denylist
    names = list(allow) if allow else list_all_template_names()

    groups: list[dict] = []
    for name in names:
        if name in deny:
            continue
        td = get_template_data(name)
        override = load_override(name)
        if not allow:
            # 자동 탐지: TemplateData + 이미지 파라미터 + transclusion 필요
            if not td or not _has_image_param(td):
                if override is None:
                    continue
        indexed = cache_get(_group_key(name))
        if indexed:
            count = indexed["total"]
        else:
            # Keep group discovery lightweight; classify body categories during index build.
            count = sum(
                is_public_product(t) for t in list_pages_using_template(name, 500)
            )
        if not allow and override is None and count < settings.MIN_TRANSCLUSIONS:
            continue
        groups.append(
            {
                "name": name,
                "label": (override or {}).get("label") or name,
                "description": (td or {}).get("description") or "",
                "count": count,
                "has_template_data": bool(td),
            }
        )

    groups.sort(key=lambda g: g["label"].casefold())
    cache_set(_GROUPS_KEY, {"groups": groups, "built_at": int(time.time())})
    return groups


# ---------------------------------------------------------------------------
# 부품군 인덱스
# ---------------------------------------------------------------------------


def _gather_titles(template: str, accepted: set[str]) -> list[str]:
    titles: list[str] = []
    seen: set[str] = set()
    for name in [template, *(accepted - {template})]:
        for title in list_pages_using_template(name, settings.MAX_PAGES_PER_GROUP):
            if title not in seen:
                seen.add(title)
                titles.append(title)
        if len(titles) >= settings.MAX_PAGES_PER_GROUP:
            break
    return titles[: settings.MAX_PAGES_PER_GROUP]


def build_group_index(template: str) -> dict:
    """부품군 인덱스를 새로 빌드한다(캐시 무시)."""
    td = get_template_data(template)
    override = load_override(template)
    accepted = {template} | get_template_redirect_names(template)

    titles = _gather_titles(template, accepted)
    wikitext_map, pageimage_map = fetch_wikitext_batch(titles)

    raw_items: list[dict] = []
    for title in titles:
        wt = wikitext_map.get(title)
        if not wt or not is_public_product(title, wt):
            continue
        fields = parse_template_fields(wt, accepted)
        if fields is None:
            continue
        skus, sku_status = (
            sku_attributes(fields) if template.casefold() == "dram" else ([], None)
        )
        normalized = normalize_product(template, fields)
        prepared_fields = normalized["fields"]
        raw_items.append(
            {
                "title": title,
                "fields": enrich_fields(prepared_fields)
                if template.casefold() == "dram"
                else prepared_fields,
                "normalized": normalized,
                "skus": skus,
                "sku_status": sku_status,
            }
        )

    image_field = find_image_field(td, {k for it in raw_items for k in it["fields"]})

    # 인포박스 `사진` 파일명 → 썸네일 일괄 해석(정규화된 파일명으로 매핑)
    filenames = []
    if image_field:
        for it in raw_items:
            fn = normalize_filename(clean_text(it["fields"].get(image_field, "")))
            if fn:
                filenames.append(fn)
    thumb_map = resolve_thumb_urls(filenames) if filenames else {}

    plan = build_field_plan(td, raw_items, override, template=template)
    facets = compute_facets(plan, raw_items)

    # 비교표 행: 이미지/이름을 제외한 전체 필드를 TemplateData 순서로 정렬
    ov_fields = (override or {}).get("fields", {})
    td_params = (td or {}).get("params", {})
    spec_fields: list[dict] = []
    for field in _candidate_fields(td, raw_items):
        if field.startswith("price:"):
            continue  # The source price row keeps its currency, date and basis together.
        if field == image_field or field in NAME_PARAMS:
            continue
        if ov_fields.get(field, {}).get("widget") == "hidden":
            continue
        label = (
            ov_fields.get(field, {}).get("label")
            or td_params.get(field, {}).get("label")
            or field
        )
        spec_fields.append({"field": field, "label": label})
    spec_field_names = [sf["field"] for sf in spec_fields]

    items: list[dict] = []
    for it in raw_items:
        attrs = item_attributes(plan, it["fields"], it["normalized"])
        image_url = None
        if image_field:
            fn = normalize_filename(clean_text(it["fields"].get(image_field, "")))
            if fn:
                image_url = thumb_map.get(fn)
        if not image_url:  # 사진 필드가 비었거나 해석 실패 시 PageImages 폴백
            image_url = pageimage_map.get(it["title"])
        spec: dict[str, str] = {}
        for field in spec_field_names:
            raw = it["fields"].get(field, "")
            if raw and raw.strip():
                spec[field] = clean_text(raw)
        items.append(
            {
                "title": it["title"],
                "url": build_page_url(it["title"]),
                "image_url": image_url,
                "display": attrs["display"],
                "num": attrs["num"],
                "tags": attrs["tags"],
                "values": attrs["values"],
                "spec": spec,
                "details": it["normalized"]["details"],
                "prices": it["normalized"]["prices"],
                "configurations": it["normalized"]["configurations"],
                **(
                    {"skus": it["skus"], "sku_status": it["sku_status"]}
                    if template.casefold() == "dram"
                    else {}
                ),
            }
        )

    card = {
        "card_tags": (override or {}).get("card_tags", []),
        "card_metric": (override or {}).get("card_metric"),
        "spec_bars": (override or {}).get("spec_bars", []),
        "sort_default": (override or {}).get("sort_default"),
        "card_fields": (override or {}).get("card_fields", []),
    }

    return {
        "template": template,
        "label": (override or {}).get("label") or template,
        "fields": (td or {}).get("params", {}),
        "spec_fields": spec_fields,
        "facets": facets,
        "items": items,
        "total": len(items),
        "card": card,
        "built_at": int(time.time()),
        "format_version": 3,
        "config_fields": list(CONFIG_FIELDS) if template == "Case" else [],
        "sku_fields": list(SKU_FIELDS) if template.casefold() == "dram" else [],
    }


def get_group_index(template: str, force: bool = False) -> dict:
    """부품군 인덱스를 캐시 우선으로 반환한다."""
    key = _group_key(template)
    if not force:
        cached = cache_get(key)
        if cached:
            return cached
    index = build_group_index(template)
    cache_set(key, index)
    return index


def refresh_group(template: str) -> dict:
    cache_delete(_group_key(template))
    return get_group_index(template, force=True)
