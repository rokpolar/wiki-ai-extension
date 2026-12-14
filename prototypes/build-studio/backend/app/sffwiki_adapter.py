"""SFFWiki (rokpolar/sffwiki) `/api/group/{template}` adapter + seed merge.

Live records are *additive*: curated seed entries (cases, 3D GLB bindings, ids)
always win; live data only adds new parametric parts and fills missing specs.
Any failure (unconfigured, unreachable, malformed) falls back to the seed or
the last good live catalog.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Optional
from urllib.parse import quote, urljoin, urlparse

import httpx

from .case_appearance import CaseAppearanceExtractor
from .config import SEED_PATH, StudioSettings
from .models import (
    AssetLookupResponse,
    CaseSpec,
    CatalogResponse,
    HardwarePartSpec,
)

log = logging.getLogger(__name__)

ALLOWED_WIKI_HOSTS = frozenset({"sffwiki.org", "www.sffwiki.org"})
WIKI_BASE_URL = "https://sffwiki.org/"

# SFFWiki template -> studio part category (Fan is split by size, see below)
TEMPLATE_CATEGORY = {
    "Motherboard": "mobo",
    "DRAM": "ram",
    "GPU": "gpu",
    "PSU": "psu",
    "CPU쿨러": "cooler",
    "Fan": "fan_top",
}
SOCKETS = {
    "mobo": "socket_mobo_itx", "ram": "socket_ram_ddr5", "gpu": "socket_gpu_pcie",
    "psu": "socket_psu_sfx", "cooler": "socket_cooler_cpu",
    "fan_top": "socket_fan_top_1", "fan_rear": "socket_fan_rear_1",
}
_NUM = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")
_SLOT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*슬롯")
_THICK_RE = re.compile(r"두께\s*(\d+(?:\.\d+)?)\s*mm", re.IGNORECASE)
_RAD_TITLE_RE = re.compile(r"(?:^|[^0-9])(120|140|240|280|360|420)(?:$|[^0-9])")


def _nums(value: Any) -> list[float]:
    if value is None:
        return []
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    return [float(m.replace(",", "")) for m in _NUM.findall(str(value))]


def _first(value: Any) -> Optional[float]:
    n = _nums(value)
    return n[0] if n else None


def _num_val(num_map: dict[str, Any], key: str) -> Optional[float]:
    val = num_map.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return None


def _pick_num(num_map: dict[str, Any], num_key: str, fields: dict[str, Any],
              field_key: Optional[str] = None) -> Optional[float]:
    """Read structured numeric value first without treating 0.0 as falsy."""
    val = _num_val(num_map, num_key)
    if val is not None:
        return val
    return _first(fields.get(field_key or num_key))


def _sanitize_wiki_url(raw: Any) -> Optional[str]:
    if not isinstance(raw, str) or not raw.strip():
        return None
    normalized = urljoin(WIKI_BASE_URL, raw.strip())
    parsed = urlparse(normalized)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_WIKI_HOSTS:
        return None
    return normalized


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9가-힣]+", "", text.lower())


def _records(payload: Any) -> list[dict]:
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("items", "results", "pages", "records", "data"):
            if isinstance(payload.get(key), list):
                return [r for r in payload[key] if isinstance(r, dict)]
    return []


def _fields(rec: dict) -> dict:
    """Extract normalized field map supporting both generic dicts and rokpolar/sffwiki v3 filter items."""
    merged: dict[str, Any] = {}
    # rokpolar/sffwiki v3 filter items expose `display`, `values`, `num`, `tags`, `spec`
    for v3_key in ("display", "values", "num", "tags"):
        sub = rec.get(v3_key)
        if isinstance(sub, dict):
            for k, v in sub.items():
                if v is None:
                    continue
                if isinstance(v, list):
                    v = ", ".join(str(x) for x in v if x is not None)
                if k not in merged or merged[k] in ("", None):
                    merged[k] = v
    if merged:
        return merged
    for key in ("fields", "infobox", "data", "properties"):
        if isinstance(rec.get(key), dict):
            return rec[key]
    return rec


def _title(rec: dict) -> str:
    for key in ("title", "name", "page", "제목", "이름"):
        if isinstance(rec.get(key), str) and rec[key].strip():
            return rec[key].strip()
    return ""


def _normalize_mobo_ff(raw: str) -> str:
    low = raw.lower()
    if "mini-itx" in low or "mini itx" in low or "itx" in low:
        return "Mini-ITX"
    if "dtx" in low:
        return "Mini-DTX"
    if "micro-atx" in low or "m-atx" in low or "matx" in low:
        return "Micro-ATX"
    if "e-atx" in low or "eatx" in low:
        return "E-ATX"
    if "atx" in low:
        return "ATX"
    return raw.strip()


def _normalize_psu_ff(raw: str) -> str:
    up = raw.upper().replace(" ", "")
    if "SFX-L" in up or "SFXL" in up:
        return "SFX-L"
    if "FLEX" in up:
        return "Flex-ATX"
    if "SFX" in up:
        return "SFX"
    if "TFX" in up:
        return "TFX"
    if "ATX" in up:
        return "ATX"
    return raw.strip()


def _build_subtitle(category: str, specs: dict[str, Any], rec: dict[str, Any]) -> str:
    bits: list[str] = ["SFFWiki DB"]
    if category == "gpu":
        if specs.get("lengthMm") is not None:
            bits.append(f"{specs['lengthMm']:g}mm")
        if specs.get("slots") is not None:
            bits.append(f"{specs['slots']:g}슬롯")
        if specs.get("tdpW") is not None:
            bits.append(f"{specs['tdpW']:g}W")
    elif category == "cooler":
        if specs.get("heightMm") is not None:
            bits.append(f"높이 {specs['heightMm']:g}mm")
        if specs.get("coolerStyle") == "low-profile":
            bits.append("로우프로파일")
        elif specs.get("coolerStyle") == "aio":
            rad = specs.get("radiatorSizeMm")
            bits.append(f"{rad:g}mm 수랭" if rad is not None else "일체형 수랭")
    elif category == "mobo":
        for k in ("socket", "chipset"):
            if rec.get(k):
                bits.append(str(rec[k]))
        if specs.get("formFactor"):
            bits.append(str(specs["formFactor"]))
    elif category == "psu":
        if specs.get("formFactor"):
            bits.append(str(specs["formFactor"]))
        if specs.get("wattage") is not None:
            bits.append(f"{specs['wattage']:g}W")
        if specs.get("lengthMm") is not None:
            bits.append(f"{specs['lengthMm']:g}mm")
    elif category == "ram":
        if rec.get("memoryStandard"):
            bits.append(str(rec["memoryStandard"]))
    elif category in ("fan_top", "fan_rear"):
        if specs.get("fanSizeMm") is not None:
            bits.append(f"{specs['fanSizeMm']:g}mm")
        if specs.get("airflowCfm") is not None:
            bits.append(f"{specs['airflowCfm']:g} CFM")
    return " · ".join(bits)


def parse_sffwiki_group_payload(template: str, payload: Any) -> list[dict]:
    """Normalize a `/api/group/{template}` response into plain dicts.

    Case   -> {title, dimensionsMm, volumeL, maxCoolerHeightMm, maxGpuLengthMm, maxGpuSlots}
    others -> {title, brand, category, specs:{...}} (HardwarePartSpec-shaped specs)
    Missing/unparseable fields are simply omitted.
    """
    out: list[dict] = []
    for rec in _records(payload):
        title = _title(rec)
        if not title:
            continue
        f = _fields(rec)
        num_map = rec.get("num") if isinstance(rec.get("num"), dict) else {}
        brand = str(f.get("제조사") or "").strip() or title.split(" ")[0]
        item: dict[str, Any] = {
            "title": title,
            "brand": brand,
            "wikiUrl": _sanitize_wiki_url(rec.get("url") or rec.get("wikiUrl")),
        }
        if template == "Case":
            dims = _nums(f.get("사이즈"))
            if len(dims) >= 3:
                item["dimensionsMm"] = dims[:3]
            if (v := _first(f.get("부피"))) is not None:
                item["volumeL"] = v
            if (v := _first(f.get("CPU 높이"))) is not None:
                item["maxCoolerHeightMm"] = v
            if (v := _first(f.get("GPU 크기"))) is not None:
                item["maxGpuLengthMm"] = v
            if (v := _pick_num(num_map, "PCIe 슬롯", f)) is not None:
                item["maxGpuSlots"] = v
            color_bits = [
                str(f.get(k)).strip()
                for k in ("색상", "컬러", "Color", "Colors", "출시 색상")
                if f.get(k)
            ]
            if color_bits:
                item["colorText"] = ", ".join(color_bits)
            desc_bits = [
                str(f.get(k)).strip()
                for k in ("비고", "특징", "설명", "재질", "패널", "측면 패널")
                if f.get(k)
            ]
            if desc_bits:
                item["descriptionText"] = " / ".join(desc_bits)
            out.append(item)
            continue
        category = TEMPLATE_CATEGORY.get(template)
        if category is None:
            continue
        specs: dict[str, Any] = {}
        if template == "GPU":
            size_str = str(f.get("크기") or "")
            dims = _nums(size_str)
            length = _num_val(num_map, "크기.length")
            width = _num_val(num_map, "크기.height")
            thick = _num_val(num_map, "크기.thickness")
            slots = _num_val(num_map, "@slot_width")
            if length is None and dims:
                length = dims[0]
            if width is None and thick is None and len(dims) >= 3:
                width, thick = dims[1], dims[2]
            if slots is None:
                m_slot = _SLOT_RE.search(size_str)
                if m_slot:
                    slots = float(m_slot.group(1))
                elif thick is not None:
                    slots = round((thick / 20.0) * 4) / 4
            if length is not None:
                specs["lengthMm"] = length
            if width is not None:
                specs["widthMm"] = width
            if thick is not None:
                specs["heightMm"] = thick
            if slots is not None:
                specs["slots"] = slots
            if (v := _pick_num(num_map, "TDP", f)) is not None:
                specs["tdpW"] = v
            if (v := _pick_num(num_map, "권장 파워", f)) is not None:
                specs["recommendedPsuW"] = v
        elif template == "CPU쿨러":
            h = _pick_num(num_map, "높이", f)
            if h is not None:
                specs["heightMm"] = h
            if (v := _pick_num(num_map, "TDP", f)) is not None:
                specs["tdpW"] = v
            rad = _pick_num(num_map, "라디에이터크기", f)
            if rad is not None:
                specs["radiatorSizeMm"] = rad
            style = str(f.get("냉각 방식") or "")
            style_low = style.lower()
            if rad is not None or "수랭" in style or "수냉" in style or "aio" in style_low:
                specs["coolerStyle"] = "aio"
                if rad is None:
                    m_rad = _RAD_TITLE_RE.search(title)
                    if m_rad:
                        specs["radiatorSizeMm"] = float(m_rad.group(1))
            elif "로우" in style or "low" in style_low:
                specs["coolerStyle"] = "low-profile"
            elif any(k in style_low for k in ("타워", "공랭", "tower")):
                if h is not None and h <= 75 and "타워" not in style:
                    specs["coolerStyle"] = "low-profile"
                else:
                    specs["coolerStyle"] = "tower"
            elif style:
                specs["coolerStyle"] = style
        elif template == "Motherboard":
            ff = str(f.get("사이즈") or "")
            if ff:
                specs["formFactor"] = _normalize_mobo_ff(ff)
            for k, label in (("socket", "소켓"), ("chipset", "칩셋")):
                if f.get(label):
                    item[k] = str(f[label]).strip()
        elif template == "PSU":
            if (v := _pick_num(num_map, "정격 출력", f)) is not None:
                specs["wattage"] = v
            ff = str(f.get("폼팩터") or "")
            if ff:
                specs["formFactor"] = _normalize_psu_ff(ff)
            depth = _num_val(num_map, "크기.D")
            if depth is not None:
                specs["lengthMm"] = depth
            else:
                size_str = str(f.get("크기") or "")
                dims = _nums(size_str)
                if "W×D" in size_str or "WxD" in size_str:
                    if len(dims) >= 2:
                        specs["lengthMm"] = dims[1]
                elif dims:
                    specs["lengthMm"] = dims[0]
        elif template == "DRAM":
            if f.get("메모리 규격"):
                item["memoryStandard"] = str(f["메모리 규격"]).strip()
            if f.get("방열판"):
                item["heatsink"] = str(f["방열판"]).strip()
        elif template == "Fan":
            fan_sz = _pick_num(num_map, "팬 크기", f)
            if fan_sz is not None:
                specs["fanSizeMm"] = fan_sz
                if fan_sz <= 92:
                    category = "fan_rear"
            if (v := _pick_num(num_map, "최대풍량", f)) is not None:
                specs["airflowCfm"] = v
            m_th = _THICK_RE.search(str(f.get("팬 크기") or ""))
            if m_th:
                specs["fanThicknessMm"] = float(m_th.group(1))
        item["category"] = category
        item["specs"] = specs
        out.append(item)
    return out


def load_seed() -> dict:
    with open(SEED_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _should_include_live_part(rec: dict[str, Any]) -> bool:
    """Whitelist SFF-compatible form factors from live SFFWiki DB."""
    cat = rec["category"]
    specs = rec.get("specs") or {}
    if cat == "mobo":
        ff = str(specs.get("formFactor") or "")
        if ff not in ("Mini-ITX", "Mini-DTX"):
            return False
    elif cat == "psu":
        ff = str(specs.get("formFactor") or "").upper()
        if ff not in ("SFX", "SFX-L"):
            return False
    elif cat in ("fan_top", "fan_rear"):
        sz = specs.get("fanSizeMm")
        if sz is None or sz < 80 or sz > 140:
            return False
    return True


def merge_live_cases(
    seed: dict,
    live_cases: list[dict],
    extractor: Optional[CaseAppearanceExtractor] = None,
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
        if not match.get("wikiTitle"):
            match["wikiTitle"] = title
            changed = True

        color_text = rec.get("colorText") or ""
        desc_text = rec.get("descriptionText") or ""
        if extractor and (color_text or desc_text):
            profile = extractor.extract(
                case_id=match["id"],
                wiki_title=match.get("wikiTitle") or title,
                color_text=color_text,
                description_text=desc_text,
            )
            if color_text.strip() and profile.finishes:
                match["finishes"] = [f.model_dump() for f in profile.finishes]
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
    by_key: dict[str, dict] = {}
    for p in parts:
        by_key[p["id"]] = p
        by_key[_norm(p["id"])] = p
        by_key[_norm(p["name"].replace("★", ""))] = p
        if p.get("wikiTitle"):
            by_key[_norm(p["wikiTitle"])] = p
        for alias in p.get("wikiAliases") or []:
            by_key[_norm(alias)] = p
    changed = False
    for rec in live:
        if "category" not in rec:
            continue
        title = rec["title"]
        match = by_key.get(slugify(title)) or by_key.get(_norm(title))
        specs = {k: v for k, v in rec["specs"].items() if v is not None}
        if match is not None:
            for k, v in specs.items():
                if match["specs"].get(k) is None:
                    match["specs"][k] = v
                    changed = True
            if rec.get("wikiUrl") and not match.get("wikiUrl"):
                match["wikiUrl"] = rec["wikiUrl"]
                changed = True
            if not match.get("wikiTitle"):
                match["wikiTitle"] = title
                changed = True
            continue
        if not _should_include_live_part(rec):
            continue
        pid = slugify(title)
        if not pid or pid in by_key:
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
        by_key[pid] = new
        by_key[_norm(title)] = new
        changed = True
    return parts, changed


class SffwikiAdapter:
    FAILURE_TTL_SEC = 30

    def __init__(self, settings: StudioSettings, clock: Callable[[], float] = time.monotonic,
                 http_get: Optional[Callable[[str], Any]] = None,
                 appearance_extractor: Optional[CaseAppearanceExtractor] = None):
        self._settings = settings
        self._clock = clock
        self._http_get = http_get or self._default_get
        self._extractor = appearance_extractor or CaseAppearanceExtractor(
            db_path=settings.db_path,
            llm_enabled=settings.STUDIO_APPEARANCE_LLM_ENABLED,
            gemini_api_key=settings.GEMINI_API_KEY,
            gemini_model=settings.STUDIO_APPEARANCE_LLM_MODEL,
        )
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._cache: Optional[tuple[float, CatalogResponse]] = None
        self._last_good_live: Optional[CatalogResponse] = None
        self._asset_meta_cache: dict[str, tuple[Optional[int], Optional[str]]] = {}

    def _asset_root_dirs(self) -> list[Path]:
        roots: list[Path] = []
        if self._settings.STUDIO_STATIC_DIR:
            p = Path(self._settings.STUDIO_STATIC_DIR)
            if p.is_dir():
                roots.append(p)
        # Dev fallback: prototypes/build-studio/public relative to backend/app/sffwiki_adapter.py
        dev_public = Path(__file__).resolve().parents[2] / "public"
        if dev_public.is_dir() and dev_public not in roots:
            roots.append(dev_public)
        return roots

    def _resolve_asset_meta(
        self, glb_url: Optional[str], radiator_glb_url: Optional[str] = None
    ) -> tuple[Optional[int], Optional[str]]:
        cache_key = f"{glb_url or ''}|{radiator_glb_url or ''}"
        cached = self._asset_meta_cache.get(cache_key)
        if cached is not None:
            return cached

        roots = self._asset_root_dirs()
        total_bytes = 0
        found_any = False
        preview_url: Optional[str] = None

        for rel in (glb_url, radiator_glb_url):
            if not rel or not rel.startswith("/"):
                continue
            clean_rel = rel.lstrip("/")
            if ".." in Path(clean_rel).parts:
                continue
            for root in roots:
                candidate = (root / clean_rel).resolve()
                try:
                    candidate.relative_to(root.resolve())
                except ValueError:
                    continue
                if candidate.is_file():
                    total_bytes += candidate.stat().st_size
                    found_any = True
                    if preview_url is None and rel == glb_url:
                        stem = candidate.stem
                        prev_rel = f"previews/{stem}.webp"
                        if (root / prev_rel).is_file():
                            preview_url = f"/{prev_rel}"
                    break

        result = (total_bytes if found_any else None, preview_url)
        self._asset_meta_cache[cache_key] = result
        return result

    @staticmethod
    def _default_get(url: str) -> Any:
        resp = httpx.get(url, timeout=4.0, follow_redirects=True)
        resp.raise_for_status()
        return resp.json()

    def _fetch_one(self, base: str, template: str) -> tuple[list[dict], bool]:
        try:
            payload = self._http_get(f"{base}/api/group/{quote(template, safe='')}")
            return parse_sffwiki_group_payload(template, payload), True
        except Exception as exc:
            log.warning("SFFWiki live fetch failed for template %s: %s", template, exc)
            return [], False

    def _fetch_live(self) -> tuple[list[dict], list[dict], int]:
        base = (self._settings.SFFWIKI_FILTER_API_URL or "").rstrip("/")
        templates = ["Case", *TEMPLATE_CATEGORY.keys()]
        live_parts: list[dict] = []
        live_cases: list[dict] = []
        succeeded = 0
        with ThreadPoolExecutor(max_workers=len(templates)) as pool:
            futures = [(t, pool.submit(self._fetch_one, base, t)) for t in templates]
            for t, fut in futures:
                rows, ok = fut.result()
                if ok:
                    if t == "Case":
                        live_cases.extend(rows)
                    else:
                        succeeded += 1
                        live_parts.extend(rows)
        return live_parts, live_cases, succeeded

    def _build(self) -> tuple[CatalogResponse, bool]:
        seed = load_seed()
        source, cases, parts, ok = "seed", seed["cases"], seed["parts"], True
        if self._settings.SFFWIKI_FILTER_API_URL:
            live_parts, live_cases, succeeded = self._fetch_live()
            if succeeded == 0 and not live_cases:
                if self._last_good_live is not None:
                    return self._last_good_live, False
                ok = False
            else:
                cases, cases_changed = merge_live_cases(seed, live_cases, self._extractor)
                parts, parts_changed = merge_live_parts(seed, live_parts)
                source = "sffwiki+seed" if (cases_changed or parts_changed) else "seed"
                ok = succeeded == len(TEMPLATE_CATEGORY)
        resp = CatalogResponse(
            source=source,  # type: ignore[arg-type]
            cases=[CaseSpec.model_validate(c) for c in cases],
            parts=[HardwarePartSpec.model_validate(p) for p in parts],
        )
        if ok and source == "sffwiki+seed":
            self._last_good_live = resp
        return resp, ok

    def lookup_asset_by_page(self, title: str) -> AssetLookupResponse:
        """Look up a real 3D GLB case or part by SFFWiki page title or alias."""
        needle = _norm(title)
        if not needle:
            return AssetLookupResponse(found=False)
        cat = self.get_catalog()
        for c in cat.cases:
            candidates = [c.id, c.name, c.wikiTitle or "", *c.wikiAliases]
            if any(_norm(cand) == needle for cand in candidates if cand):
                page_title = c.wikiTitle or c.name
                file_size, preview_url = self._resolve_asset_meta(c.glbUrl)
                return AssetLookupResponse(
                    found=True,
                    kind="case",
                    id=c.id,
                    name=c.name,
                    brand=c.brand,
                    category="case",
                    wikiTitle=page_title,
                    wikiUrl=c.wikiUrl,
                    glbUrl=c.glbUrl,
                    fileSizeBytes=file_size,
                    previewUrl=preview_url,
                    dimensionsMm=c.dimensionsMm,
                    finishes=c.finishes,
                    fixedParts=c.fixedParts,
                    embedUrl=f"/build-studio/?embed=case&case={quote(c.id)}",
                    studioUrl=f"/build-studio/?case={quote(c.id)}",
                )
        for p in cat.parts:
            if p.modelTier != "glb" or not p.glbUrl:
                continue
            candidates = [p.id, p.name.replace("★", ""), p.wikiTitle or "", *p.wikiAliases]
            if any(_norm(cand) == needle for cand in candidates if cand):
                page_title = p.wikiTitle or p.name.replace("★", "").strip()
                dims: Optional[list[float]] = None
                if p.specs.lengthMm or p.specs.widthMm or p.specs.heightMm:
                    dims = [
                        p.specs.lengthMm or 0.0,
                        p.specs.widthMm or 0.0,
                        p.specs.heightMm or 0.0,
                    ]
                file_size, preview_url = self._resolve_asset_meta(p.glbUrl, p.radiatorGlbUrl)
                return AssetLookupResponse(
                    found=True,
                    kind="part",
                    id=p.id,
                    name=p.name,
                    brand=p.brand,
                    category=p.category,
                    wikiTitle=page_title,
                    wikiUrl=p.wikiUrl,
                    glbUrl=p.glbUrl,
                    radiatorGlbUrl=p.radiatorGlbUrl,
                    fileSizeBytes=file_size,
                    previewUrl=preview_url,
                    dimensionsMm=dims,
                    embedUrl=f"/build-studio/?embed=part&title={quote(page_title)}",
                    studioUrl=f"/build-studio/?part={quote(p.id)}",
                )
        return AssetLookupResponse(found=False)

    def _seed_catalog(self) -> CatalogResponse:
        seed = load_seed()
        return CatalogResponse(
            source="seed",
            cases=[CaseSpec.model_validate(c) for c in seed["cases"]],
            parts=[HardwarePartSpec.model_validate(p) for p in seed["parts"]],
        )

    def get_catalog(self) -> CatalogResponse:
        now = self._clock()
        with self._lock:
            if self._cache and self._cache[0] > now:
                return self._cache[1]
        # Single-flight refresh prevents thundering herd on cache expiry
        with self._refresh_lock:
            now = self._clock()
            with self._lock:
                if self._cache and self._cache[0] > now:
                    return self._cache[1]
            try:
                resp, ok = self._build()
            except Exception as exc:
                log.exception("Catalog build failed; serving fallback catalog: %s", exc)
                resp = self._last_good_live if self._last_good_live is not None else self._seed_catalog()
                ok = False
            ttl = self._settings.SFFWIKI_CACHE_TTL_SEC if ok else self.FAILURE_TTL_SEC
            with self._lock:
                self._cache = (self._clock() + ttl, resp)
            return resp
