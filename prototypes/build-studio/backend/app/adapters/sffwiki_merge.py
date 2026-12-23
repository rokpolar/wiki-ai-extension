"""Merge normalized SFFWiki records into the curated Studio seed catalog."""
from __future__ import annotations

import json
from typing import Any, Callable, Optional

from .case_appearance import AppearanceInput, CaseAppearanceExtractor
from ..domain.wiki_titles import title_key
from .sffwiki_parser import SOCKETS, _build_subtitle, _norm, slugify
from .wiki_identity import PageRef


def _should_include_live_part(rec: dict[str, Any]) -> bool:
    """Whitelist SFF-compatible form factors from live SFFWiki DB."""
    cat = rec["category"]
    specs = rec.get("specs") or {}
    if cat == "mobo":
        ff = str(specs.get("formFactor") or "")
        if ff not in ("Mini-ITX", "Mini-DTX", "Micro-ATX"):
            return False
    elif cat == "psu":
        ff = str(specs.get("formFactor") or "").upper()
        if ff not in ("SFX", "SFX-L", "ATX"):
            return False
    elif cat in ("fan_top", "fan_rear"):
        sz = specs.get("fanSizeMm")
        if sz is None or sz < 80 or sz > 140:
            return False
    return True


def relocate_seed(seed: dict, pages: dict[str, PageRef | None]) -> dict[str, str]:
    """Rename seed items whose wiki page was moved, before any alias index is built from them.

    The old title stays as an alias and ids never change. Returns the former title by item id. A
    redirect onto another curated product is not a move, so both products keep their titles.
    """
    items = [item for item in [*seed["cases"], *seed["parts"]] if item.get("wikiTitle") and not item.get("isGeneric")]
    taken = {title_key(item["wikiTitle"]) for item in items}
    moved: dict[str, str] = {}
    for item in items:
        old = item["wikiTitle"]
        page = pages.get(old)
        if page is None or not page.redirected or page.ambiguous or title_key(page.title) in taken:
            continue
        item["wikiTitle"] = page.title
        item["wikiUrl"] = None  # filled from the live record or the title
        item["wikiAliases"] = [old, *(alias for alias in item.get("wikiAliases") or [] if alias != page.title)]
        moved[item["id"]] = old
    return moved


def _link_title(record: dict, title: str) -> bool:
    if not record.get("wikiTitle"):
        record["wikiTitle"] = title
        return True
    aliases = record.setdefault("wikiAliases", [])
    known = {_norm(value) for value in [record["wikiTitle"], *aliases]}
    if _norm(title) not in known:
        aliases.append(title)
        return True
    return False


def merge_live_cases(
    seed: dict,
    live_cases: list[dict],
    extractor: Optional[CaseAppearanceExtractor] = None,
    on_llm_cache_miss: Optional[Callable[[AppearanceInput], None]] = None,
) -> tuple[list[dict], bool]:
    """Enrich seed cases with live SFFWiki wikiUrl and rule/LLM-extracted official finishes."""
    cases = [json.loads(json.dumps(c)) for c in seed["cases"]]
    if not live_cases:
        return cases, False

    by_key: dict[str, dict] = {}
    for c in cases:
        by_key[_norm(c["id"])] = c
        by_key[_norm(c["name"])] = c
        if c.get("wikiTitle"):
            by_key[_norm(c["wikiTitle"])] = c
        for alias in c.get("wikiAliases") or []:
            by_key[_norm(alias)] = c

    changed = False
    for rec in live_cases:
        title = rec.get("title") or ""
        n = _norm(title)
        if not n:
            continue
        match = by_key.get(n)
        if match is None:
            continue
        if rec.get("wikiUrl") and not match.get("wikiUrl"):
            match["wikiUrl"] = rec["wikiUrl"]
            changed = True
        if _link_title(match, title):
            changed = True

        color_text = rec.get("colorText") or ""
        desc_text = rec.get("descriptionText") or ""
        if extractor and (color_text or desc_text):
            profile = extractor.extract(
                case_id=match["id"],
                wiki_title=match.get("wikiTitle") or title,
                color_text=color_text,
                description_text=desc_text,
                allow_llm=False,
                on_llm_cache_miss=on_llm_cache_miss,
            )
            if color_text.strip() and profile.finishes:
                # Keep the wiki color list and use the Apollo model’s calibrated materials
                # for matching finishes.
                calibrated = {}
                if match["id"] == "mcprue-apollo-s-v5":
                    calibrated = {f["id"]: f for f in match.get("finishes", [])}
                match["finishes"] = [calibrated.get(f.id) or f.model_dump() for f in profile.finishes]
                valid_ids = {f.id for f in profile.finishes}
                if match.get("defaultFinish") not in valid_ids:
                    match["defaultFinish"] = profile.finishes[0].id
                match["appearanceSource"] = profile.source
                changed = True
            if profile.fixedParts:
                # Merge without losing curated seed fixedParts
                existing_roles = {fp.get("role") for fp in match.get("fixedParts") or []}
                merged_fp = list(match.get("fixedParts") or [])
                for fp in profile.fixedParts:
                    if fp.role not in existing_roles:
                        merged_fp.append(fp.model_dump())
                match["fixedParts"] = merged_fp
                changed = True
            if profile.defaultLed and not match.get("defaultLed"):
                match["defaultLed"] = profile.defaultLed.model_dump()
                changed = True

    return cases, changed


def merge_live_parts(seed: dict, live: list[dict]) -> tuple[list[dict], bool]:
    """Merge normalized live part records into seed parts. Returns (parts, changed)."""
    parts = [json.loads(json.dumps(p)) for p in seed["parts"]]
    for p in parts:
        p.setdefault("source", "seed")
    by_title: dict[tuple[str, str], list[dict]] = {}
    by_alias: dict[tuple[str, str], list[dict]] = {}
    ids = {p["id"] for p in parts}
    for p in parts:
        if p.get("isGeneric"):
            continue
        category = p["category"]
        if p.get("wikiTitle"):
            by_title.setdefault((category, _norm(p["wikiTitle"])), []).append(p)
        names = [p["id"], p["name"], *(p.get("wikiAliases") or [])]
        for alias in {_norm(name) for name in names}:
            by_alias.setdefault((category, alias), []).append(p)
    changed = False
    records = [rec for rec in live if "category" in rec]
    # Canonical rows take precedence over legacy alias rows for shared specs and URLs.
    records.sort(key=lambda rec: (rec["category"], _norm(rec["title"])) not in by_title)
    for rec in records:
        title = rec["title"]
        key = (rec["category"], _norm(title))
        matches = by_title.get(key) or by_alias.get(key, [])
        specs = {k: v for k, v in rec["specs"].items() if v is not None}
        if rec.get("memoryStandard"):
            specs["memoryStandard"] = rec["memoryStandard"]
        for match in matches:
            for k, v in specs.items():
                if match["specs"].get(k) is None:
                    match["specs"][k] = v
                    changed = True
            live_url, current_url = rec.get("wikiUrl"), match.get("wikiUrl")
            if live_url and live_url != current_url and (key in by_title or not current_url):
                match["wikiUrl"] = live_url
                changed = True
            if _link_title(match, title):
                changed = True
        if matches:
            continue
        if not _should_include_live_part(rec):
            continue
        pid = slugify(title)
        if not pid or pid in ids:
            continue
        new = {
            "id": pid,
            "category": rec["category"],
            "brand": rec.get("brand") or title.split(" ")[0],
            "name": title,
            "subtitle": _build_subtitle(rec["category"], specs, rec),
            "modelTier": "parametric",
            "source": "sffwiki",
            "socketId": SOCKETS[rec["category"]],
            "specs": specs,
            "wikiTitle": title,
        }
        if rec.get("wikiUrl"):
            new["wikiUrl"] = rec["wikiUrl"]
        parts.append(new)
        ids.add(pid)
        by_title[key] = [new]
        changed = True
    return parts, changed
