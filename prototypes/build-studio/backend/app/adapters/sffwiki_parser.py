"""Normalize records from SFFWiki's group API."""
from __future__ import annotations

import re
from typing import Any, Callable, Optional
from urllib.parse import urljoin, urlparse

from ..domain.models import RADIATOR_SIZES_MM
from ..domain.wiki_titles import clean_title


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


_N = r"\d+(?:,\d{3})*(?:\.\d+)?"
# A measured number, also when it opens a range ("55~70 mm") or a size ("330 × 156 × 60 mm").
_MM_RE = re.compile(rf"(?<!\d)({_N})(?:\s*(?:mm\s*)?[~\-–/×xX*]\s*{_N}){{0,2}}\s*mm", re.IGNORECASE)
_GPU_LENGTH_RE = re.compile(rf"길이\s*:?\s*(?:최대\s*)?({_N})")
_GPU_THICKNESS_RE = re.compile(
    rf"두께\s*:?\s*(?:최대\s*)?({_N})(?:\s*(?:mm\s*)?[~\-–/]\s*({_N}))?\s*mm", re.IGNORECASE)
_OTHER_GPU_SIZE_RE = re.compile(rf"(?:높이|두께|폭|너비)\s*:?\s*(?:최대\s*)?{_N}\s*(?:mm)?", re.IGNORECASE)
_SLOT_COUNT_RE = re.compile(rf"{_N}\s*-?\s*(?:슬롯|slots?)", re.IGNORECASE)
_SIZE_CHAIN_RE = re.compile(rf"(?<!\d){_N}(?:\s*(?:mm\s*)?[×xX*]\s*{_N})+", re.IGNORECASE)
_RADIATOR_RE = re.compile(
    r"(?<![\d.])(" + "|".join(map(str, RADIATOR_SIZES_MM)) + r")(?!\d)(?!\s*(?:mm\s*)?(?:팬|fan))", re.IGNORECASE)
_UNSUPPORTED_RE = re.compile(
    r"미지원|불가|비호환|제외|(?:지원|호환|장착)(?:하지|되지|할 수|이|은|는)?\s*(?:않|없|안)|not supported|unsupported",
    re.IGNORECASE)
_SANDWICH_RE = re.compile(r"샌드위치|sandwich", re.IGNORECASE)
# "Sandwich" also names a panel material, so free text has to say that it means the layout.
_SANDWICH_LAYOUT_RE = re.compile(
    r"(?:샌드위치\s*(?:식|형|타입|레이아웃|구조|배치|구성|방식|케이스)|sandwich[\s-]*(?:style|layout|structure|chassis|case))",
    re.IGNORECASE)
_DIRECT_RE = re.compile(r"다이렉트|(?<![a-z])direct(?![a-z])", re.IGNORECASE)
_LAYOUT_DOUBT_RE = re.compile(r"미지원|불가|아니|아닌|아님|않|또는|혹은|전환|변경|선택|\b(?:not|non|or)\b", re.IGNORECASE)
RADIATOR_FIELDS = ("수냉", "수랭", "라디에이터", "라디에이터 호환", "라디에이터 지원", "수냉 호환", "수랭 호환")
LAYOUT_FIELDS = ("레이아웃", "내부 구조", "구조", "layout", "Layout")
CASE_MOBO_FACTORS = ("Mini-ITX", "Mini-DTX", "Micro-ATX", "ATX", "E-ATX")
CASE_PSU_FACTORS = ("TFX", "SFX", "SFX-L", "ATX", "Flex ATX")


def _nums(value: Any) -> list[float]:
    if value is None:
        return []
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    return [float(m.replace(",", "")) for m in _NUM.findall(str(value))]


def _first(value: Any) -> Optional[float]:
    n = _nums(value)
    return n[0] if n else None


def _measure(value: Any, *labelled: re.Pattern[str]) -> Optional[float]:
    """The first length in mm, else the first number that is not a slot count: "3슬롯 모드 74" reads as 74."""
    for pattern in (*labelled, _MM_RE):
        if isinstance(value, str) and (match := pattern.search(value)):
            return _first(match[1])
    return _first(_SLOT_COUNT_RE.sub(" ", value) if isinstance(value, str) else value)


def _gpu_length(value: Any) -> Optional[float]:
    text = _OTHER_GPU_SIZE_RE.sub(" ", _GPU_THICKNESS_RE.sub(" ", str(value or "")))
    return _measure(text, _GPU_LENGTH_RE)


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
    if isinstance(payload, dict):
        payload = next((payload[key] for key in ("items", "results", "pages", "records", "data")
                        if isinstance(payload.get(key), list)), None)
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def check_group_payload(payload: Any) -> None:
    """Raise ValueError unless this is a real answer, so that only a real empty list means "no records"."""
    rows = _records(payload)
    if isinstance(payload, dict):
        if payload.get("error"):
            raise ValueError("group response reports an error")
        listed = any(payload.get(key) == [] for key in ("items", "results", "pages", "records", "data"))
    else:
        listed = payload == []
    if not rows and not listed:
        raise ValueError("unexpected group response")
    if rows and not any(map(_title, rows)):
        raise ValueError("group records without titles")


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
    for key in ("page_title", "wikiTitle", "title", "name", "page", "제목", "이름"):
        if isinstance(rec.get(key), str) and rec[key].strip():
            return rec[key].strip()
    return ""


def _normalize_mobo_ff(raw: str) -> str:
    low = re.sub(r"[\s_]+", "-", raw.strip().lower())
    if "itx" in low:
        return "Mini-ITX"
    if "dtx" in low:
        return "Mini-DTX"
    if any(name in low for name in ("micro-atx", "microatx", "m-atx", "matx")):
        return "Micro-ATX"
    if "e-atx" in low or "eatx" in low:
        return "E-ATX"
    if "atx" in low:
        return "ATX"
    return raw.strip()


def _normalize_psu_ff(raw: str) -> str:
    up = re.sub(r"[\s_-]+", "", raw.upper())
    if "SFXL" in up:
        return "SFX-L"
    if "FLEX" in up:
        return "Flex ATX"
    if "SFX" in up:
        return "SFX"
    if "TFX" in up:
        return "TFX"
    if "ATX" in up:
        return "ATX"
    return raw.strip()


def _form_factors(raw: Any, normalize: Callable[[str], str], known: tuple[str, ...]) -> list[str]:
    """The known form factors of a compatibility list, in the order of ``known``."""
    # A bracketed note qualifies its form factor; only a refusal changes what is supported. "SFX (ATX 불가)"
    # refuses another one.
    def note(match: re.Match[str]) -> str:
        return " 미지원" if _UNSUPPORTED_RE.search(match[1]) and normalize(match[1]) not in known else ""

    text = re.sub(r"\(([^()]*)\)", note, str(raw or ""))
    names = {normalize(bit) for bit in re.split(r"[,/;·|\n]|(?i:<br\s*/?>)", text) if not _UNSUPPORTED_RE.search(bit)}
    return [name for name in known if name in names]


def _gpu_thickness(num_map: dict[str, Any], f: dict[str, Any]) -> Optional[float]:
    """The thickest card any configuration takes."""
    if stated := _pick_num(num_map, "GPU 최대 두께", f):
        return stated
    text = str(f.get("GPU 크기") or "")
    if found := _nums(" ".join(value for match in _GPU_THICKNESS_RE.findall(text) for value in match)):
        return max(found)
    # An unlabelled "length × height × thickness".
    chain = _SIZE_CHAIN_RE.search(text)
    dims = _nums(chain[0]) if chain else []
    return dims[2] if len(dims) == 3 and 0 < dims[2] == min(dims) else None


def _radiator_sizes(f: dict[str, Any]) -> list[int]:
    sizes: set[int] = set()
    for key in RADIATOR_FIELDS:
        for clause in re.split(r"[,;·\n]", str(f.get(key) or "")):
            if not _UNSUPPORTED_RE.search(clause):
                sizes.update(int(mm) for mm in _RADIATOR_RE.findall(_SIZE_CHAIN_RE.sub(" ", clause)))
    return sorted(sizes)


def _layout_hint(f: dict[str, Any]) -> Optional[str]:
    """The chassis layout, only when the page states exactly one."""
    fields = " / ".join(str(f[key]) for key in LAYOUT_FIELDS if f.get(key))
    prose = " / ".join(str(f[key]) for key in ("비고", "특징", "설명") if f.get(key))
    sandwich = bool(_SANDWICH_RE.search(fields) or _SANDWICH_LAYOUT_RE.search(prose))
    direct = bool(_DIRECT_RE.search(fields))
    if sandwich == direct or _LAYOUT_DOUBT_RE.search(fields):
        return None
    if sandwich and not _SANDWICH_RE.search(fields) and (_DIRECT_RE.search(prose) or _LAYOUT_DOUBT_RE.search(prose)):
        return None
    return "sandwich" if sandwich else "direct"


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
    return " / ".join(bits)


def parse_sffwiki_group_payload(template: str, payload: Any) -> list[dict]:
    """Normalize a `/api/group/{template}` response into plain dicts.

    Case   -> {title, dimensionsMm, volumeL, maxCoolerHeightMm, maxGpuLengthMm, maxGpuThicknessMm, maxGpuSlots,
               supportedMotherboards, supportedPsuFormFactors, radSupportMm, layout}
    others -> {title, brand, category, specs:{...}} (HardwarePartSpec-shaped specs)
    Any of them may carry `colorText`, the page's raw color fields.
    Missing/unparseable fields are simply omitted.
    """
    out: list[dict] = []
    for rec in _records(payload):
        try:
            title = clean_title(_title(rec))
        except ValueError:
            continue  # no document can have this title
        f = _fields(rec)
        raw_num = rec.get("num")
        num_map: dict[str, Any] = raw_num if isinstance(raw_num, dict) else {}
        brand = str(f.get("제조사") or "").strip() or title.split(" ")[0]
        item: dict[str, Any] = {
            "title": title,
            "brand": brand,
            "wikiUrl": _sanitize_wiki_url(rec.get("url") or rec.get("wikiUrl")),
        }
        color_bits = [
            str(f.get(k)).strip()
            for k in ("색상", "컬러", "Color", "Colors", "출시 색상")
            if f.get(k)
        ]
        if color_bits:
            item["colorText"] = ", ".join(color_bits)
        if template == "Case":
            case_dims: list[float | None] = [_num_val(num_map, f"사이즈.{axis}") for axis in "WDH"]
            if any(dim is None for dim in case_dims):
                case_dims = list(_nums(f.get("사이즈"))[:3])
            if len(case_dims) == 3:
                item["dimensionsMm"] = case_dims
            if (v := _first(f.get("부피"))) is not None:
                item["volumeL"] = v
            if (v := _measure(f.get("CPU 높이"))) is not None:
                item["maxCoolerHeightMm"] = v
            if (v := _gpu_length(f.get("GPU 크기"))) is not None:
                item["maxGpuLengthMm"] = v
            if (v := _gpu_thickness(num_map, f)) is not None:
                item["maxGpuThicknessMm"] = v
            if boards := _form_factors(f.get("메인보드 호환"), _normalize_mobo_ff, CASE_MOBO_FACTORS):
                item["supportedMotherboards"] = boards
            if psus := _form_factors(f.get("파워서플라이 호환"), _normalize_psu_ff, CASE_PSU_FACTORS):
                item["supportedPsuFormFactors"] = psus
            if radiators := _radiator_sizes(f):
                item["radSupportMm"] = radiators
            if layout := _layout_hint(f):
                item["layout"] = layout
            if (v := _pick_num(num_map, "PCIe 슬롯", f)) is not None:
                item["maxGpuSlots"] = v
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
            for tube_key in ("튜브길이", "튜브 길이", "호스길이", "호스 길이"):
                tube_len = _pick_num(num_map, tube_key, f)
                if tube_len is None:
                    continue
                raw_tube = str(f.get(tube_key) or "").lower()
                if "cm" in raw_tube and "mm" not in raw_tube and tube_len < 100:
                    tube_len *= 10.0
                if 150 <= tube_len <= 800:
                    specs["tubeLengthMm"] = tube_len
                    break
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
            for spec, axis in (("widthMm", "W"), ("heightMm", "H")):
                if (value := _num_val(num_map, f"크기.{axis}")) is not None:
                    specs[spec] = value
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
