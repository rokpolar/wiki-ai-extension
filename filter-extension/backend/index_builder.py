"""부품군별 인덱스(제품 레코드 + 패싯)를 빌드/캐시한다."""

from __future__ import annotations

import time
import logging

from cache import cache_get, cache_set
from build_guard import BuildBusy, distributed_build
from projection import (
    HIDDEN_FIELDS,
    read_projection,
    CONTRACT,
    is_test_document,
    public_product_document,
)
import hashlib
import threading
from contextlib import contextmanager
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
    IncompleteWikiResponse,
    build_page_url,
    count_ns0_transclusions,
    fetch_wikitext_batch,
    get_template_data,
    get_template_redirect_names,
    list_all_template_names,
    list_pages_using_template,
    normalize_filename,
    resolve_thumb_urls,
)
from normalize import clean_text
from memory_specs import SKU_FIELDS, capacity_scopes, enrich_fields, sku_attributes
from overrides_loader import load_override
from template_parse import parse_template_fields

_LOGGER = logging.getLogger(__name__)
_GROUPS_KEY = "filter:v5:groups"
# Fixed-size lock table and bounded worker slots avoid unbounded per-title state.
_BUILD_LOCKS = [threading.Lock() for _ in range(32)]
_BUILD_SLOTS = threading.BoundedSemaphore(2)
_GROUPS_LOCK = threading.Lock()


@contextmanager
def _build_slot():
    if not _BUILD_SLOTS.acquire(timeout=1):
        raise BuildBusy("필터 빌드가 진행 중입니다. 잠시 후 다시 시도하세요.")
    try:
        yield
    finally:
        _BUILD_SLOTS.release()


def _stale(cached, reason=None):
    return {
        **cached,
        "stale": True,
        "refresh_error": getattr(reason, "code", "WIKI_ERROR"),
        **(
            {"refresh_error_detail": str(reason)}
            if isinstance(reason, IncompleteWikiResponse)
            else {}
        ),
        "age_seconds": max(0, int(time.time()) - cached.get("built_at", 0)),
    }


def _group_key(template: str) -> str:
    return f"filter:v5:group:{template}"


# ---------------------------------------------------------------------------
# 부품군 목록
# ---------------------------------------------------------------------------


def _has_image_param(td: dict | None) -> bool:
    return find_image_field(td, set()) is not None


def _list_part_groups(force: bool = False) -> list[dict]:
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
        count = count_ns0_transclusions(name, cap=500)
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
    cache_set(
        _GROUPS_KEY + ":lastgood", {"groups": groups}, ttl=settings.STALE_CACHE_TTL_SEC
    )
    return groups


def list_part_groups(force: bool = False) -> list[dict]:
    with _GROUPS_LOCK:
        try:
            return _list_part_groups(force)
        except Exception:
            cached = cache_get(_GROUPS_KEY + ":lastgood")
            if cached and not force:
                return cached["groups"]
            raise


# ---------------------------------------------------------------------------
# 부품군 인덱스
# ---------------------------------------------------------------------------


def _gather_titles(template: str, accepted: set[str]) -> list[str]:
    titles: list[str] = []
    seen: set[str] = set()
    names = [template, *sorted(accepted - {template})]
    limit = settings.MAX_PAGES_PER_GROUP
    for position, name in enumerate(names):
        for title in list_pages_using_template(name, limit):
            if title not in seen:
                seen.add(title)
                titles.append(title)
                if len(titles) > limit:
                    raise IncompleteWikiResponse(
                        f"Group {template!r} exceeds the {limit} page limit across aliases"
                    )
        if len(titles) == limit and position < len(names) - 1:
            raise IncompleteWikiResponse(
                f"Group {template!r} reached the {limit} page limit with unread template aliases"
            )
    return titles


def _default_currency(items):
    from collections import Counter

    counts = Counter(
        m["currency"]
        for item in items
        for m in item["money"].values()
        if m["currency"] != "UNKNOWN"
    )
    if "KRW" in counts:
        return "KRW"
    return (
        min(counts, key=lambda currency: (-counts[currency], currency))
        if counts
        else None
    )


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
        if wt is None:
            raise RuntimeError(f"Partial wiki response: missing page {title}")
        if not wt:
            continue
        fields = parse_template_fields(wt, accepted)
        if fields is None:
            continue
        # Explicit fixtures only: never hide a real model merely containing "test".
        if not public_product_document(title, wt) or is_test_document(fields, wt):
            continue
        dram = template.casefold() == "dram"
        skus, sku_status = sku_attributes(fields) if dram else ([], None)
        scopes = capacity_scopes(fields.get("용량", "")) if dram else None
        raw_items.append(
            {
                "title": title,
                "fields": enrich_fields(fields) if dram else fields,
                "skus": skus,
                "sku_status": sku_status,
                **({"capacity_scopes": scopes} if scopes else {}),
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

    plan = build_field_plan(td, raw_items, override)
    facets = compute_facets(plan, raw_items)

    # 비교표 행: 이미지/이름을 제외한 전체 필드를 TemplateData 순서로 정렬
    ov_fields = (override or {}).get("fields", {})
    td_params = (td or {}).get("params", {})
    spec_fields: list[dict] = []
    for field in _candidate_fields(td, raw_items):
        if field == image_field or field in NAME_PARAMS or field in HIDDEN_FIELDS:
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
        attrs = item_attributes(plan, it["fields"])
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
                "money": attrs["money"],
                "configurations": attrs["configurations"],
                "spec": spec,
                **(
                    {
                        "skus": it["skus"],
                        "sku_status": it["sku_status"],
                        **(
                            {"capacity_scopes": it["capacity_scopes"]}
                            if it.get("capacity_scopes")
                            else {}
                        ),
                    }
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
        "built_at": time.time(),
        "format_version": 4,
        "stale": False,
        "fresh_for_seconds": settings.CACHE_TTL_SEC,
        "stale_for_seconds": settings.STALE_CACHE_TTL_SEC,
        "price_currencies": sorted(
            {
                m["currency"]
                for item in items
                for m in item["money"].values()
                if m["currency"] != "UNKNOWN"
            }
        ),
        "default_currency": _default_currency(items),
        "configuration_fields": sorted(
            {
                definition["param"] + "." + axis
                if definition["kind"] == "dimensions"
                else definition["param"]
                for it in raw_items
                if (data := read_projection(it["fields"]))
                for definition in CONTRACT["categories"][data["category"]][
                    "configurations"
                ].values()
                if definition.get("param")
                for axis in (definition.get("axes") or [""])
            }
        ),
        "sku_fields": list(SKU_FIELDS) if template.casefold() == "dram" else [],
    }


def get_group_index(template: str, force: bool = False) -> dict:
    """Singleflight builds publish a complete replacement and preserve last good."""
    key = _group_key(template)
    if not force:
        cached = cache_get(key)
        if cached:
            return cached
    lock = _BUILD_LOCKS[
        int(hashlib.sha256(template.encode()).hexdigest(), 16) % len(_BUILD_LOCKS)
    ]
    started = time.time()
    with lock:
        # Concurrent refresh callers reuse the build that just completed.
        cached = cache_get(key)
        if cached and (not force or cached.get("built_at", 0) >= started):
            return cached
        try:
            with _build_slot(), distributed_build(template) as verify_lease:
                index = build_group_index(template)
                verify_lease()
                cache_set(key + ":lastgood", index, ttl=settings.STALE_CACHE_TTL_SEC)
                cache_set(key, index)
                return index
        except Exception as exc:
            if isinstance(exc, IncompleteWikiResponse):
                _LOGGER.warning("Filter group %r build rejected: %s", template, exc)
            cached = cached or cache_get(key + ":lastgood")
            if cached and not force:
                return _stale(cached, exc)
            raise


def refresh_group(template: str) -> dict:
    # Never delete the old snapshot before a replacement has succeeded.
    return get_group_index(template, force=True)
