"""Conservative public-spec normalization. Descriptions never become numeric evidence."""

import re
import unicodedata

from normalize import clean_text

CONFIG_FIELDS = (
    "CPU 높이",
    "GPU 크기",
    "GPU 높이",
    "GPU 너비",
    "GPU 슬롯",
    "PCIe 슬롯",
    "GPU 배플",
    "케이스 구성",
)
PRICE_FIELDS = {"출시가격", "출시 가격", "가격"}
MEMORY_FIELDS = {"메모리 호환", "DDR 버전", "메모리 규격", "메모리 타입"}
BOARD_FIELDS = {"메인보드 호환", "폼팩터", "폼 팩터", "보드 규격"}
EXCLUDED_TITLES = {
    "테스트",
    "테스트 메인보드",
    "testcpu",
    "testcpu2",
    "testgpu",
    "testmotherboard",
    "testcpu쿨러",
    "testfan",
    "testlaptop",
    "testminipc",
    "testmonitor",
    "testpsu",
    "testssd",
    "testtabletpc",
    "testdram",
}
NUMBER = r"\d+(?:\.\d+)?"
LENGTH = rf"(?P<n>{NUMBER})\s*(?P<u>mm|cm|밀리미터|센티미터)"
AXES = {
    "length": r"길이|length|깊이|depth",
    "height": r"높이|height",
    "width": r"너비|폭|width|두께|thickness",
}


def text(raw):
    return unicodedata.normalize("NFKC", clean_text(raw)).replace("−", "-")


def is_public_product(title, wikitext=""):
    if title.replace("_", " ").strip().casefold() in EXCLUDED_TITLES:
        return False
    return not re.search(
        r"\[\[(?:분류|Category)\s*:\s*(?:테스트(?: 문서)?|샌드박스|Test pages)\s*(?:\||\]\])",
        wikitext,
        re.I,
    )


def length_mm(raw, axis=None):
    """Require mm/cm evidence and an explicit axis, or one bare dimension."""
    value = text(raw)
    patterns = []
    if axis:
        label = AXES[axis]
        patterns = [
            rf"(?:{label})\s*(?:최대|max(?:imum)?|[:：=])?\s*{LENGTH}",
            rf"{LENGTH}\s*(?:\((?:{label})\)|(?:{label}))",
        ]
    matches = []
    for pattern in patterns:
        matches.extend(re.finditer(pattern, value, re.I))
    if not matches:
        bare = re.fullmatch(
            rf"\s*(?:최대|max(?:imum)?|[≤<]=?)?\s*(?:약\s*)?{LENGTH}\s*(?:이하|이내)?\s*(?:\([^)]*\))?\s*",
            value,
            re.I,
        )
        matches = (
            [bare] if bare and len(list(re.finditer(LENGTH, value, re.I))) == 1 else []
        )
    values = {
        float(m["n"]) * (10 if m["u"].casefold() in {"cm", "센티미터"} else 1)
        for m in matches
    }
    return next(iter(values)) if len(values) == 1 and min(values) > 0 else None


def canonical_tags(field, raw, template=""):
    value = text(raw)
    if field in MEMORY_FIELDS:
        # DDR5, LPDDR5 and GDDR5 are different standards; speed is a separate fact.
        matches = re.finditer(
            r"(?<![A-Za-z])((?:LPDDR|GDDR|DDR)\s*-?\s*[1-9]X?)(?![A-Za-z0-9])",
            value,
            re.I,
        )
        return list(
            dict.fromkeys(
                re.sub(r"[\s-]", "", m[1].upper())
                for m in matches
                if not re.match(
                    r"\s*(?:미지원|지원하지|not supported|unsupported)",
                    value[m.end() :],
                    re.I,
                )
            )
        )
    if field in BOARD_FIELDS or field == "사이즈" and template == "Motherboard":
        pattern = r"(?<![A-Za-z])(?:deep[ -]?itx|mini[ -]?dtx|mini[ -]?itx|m[ -]?itx|micro[ -]?atx|m[ -]?atx|e[ -]?atx|atx|dtx|itx)(?![A-Za-z])"
        names = {
            "deepitx": "Deep-ITX",
            "minidtx": "Mini-DTX",
            "miniitx": "Mini-ITX",
            "mitx": "Mini-ITX",
            "itx": "Mini-ITX",
            "microatx": "microATX",
            "matx": "microATX",
            "eatx": "E-ATX",
            "atx": "ATX",
            "dtx": "DTX",
        }
        return list(
            dict.fromkeys(
                names[re.sub(r"[\s-]", "", m.casefold())]
                for m in re.findall(pattern, value, re.I)
            )
        )
    if field in {"제조사", "칩셋제조사", "칩셋 제조사"}:
        aliases = {
            "amd": "AMD",
            "에이엠디": "AMD",
            "advancedmicrodevices": "AMD",
            "intel": "Intel",
            "인텔": "Intel",
            "intelcorporation": "Intel",
            "nvidia": "NVIDIA",
            "엔비디아": "NVIDIA",
            "asus": "ASUS",
            "에이수스": "ASUS",
            "asustek": "ASUS",
            "msi": "MSI",
            "기가바이트": "GIGABYTE",
            "gigabyte": "GIGABYTE",
            "애즈락": "ASRock",
            "asrock": "ASRock",
            "실버스톤": "SilverStone",
            "silverstone": "SilverStone",
            "ssupd": "SSUPD",
            "프랙탈디자인": "Fractal Design",
            "fractaldesign": "Fractal Design",
            "리안리": "LIAN LI",
            "lianli": "LIAN LI",
            "corsair": "CORSAIR",
            "커세어": "CORSAIR",
            "formd": "FormD",
            "gskill": "G.Skill",
            "thermalright": "Thermalright",
            "noctua": "Noctua",
        }
        key = re.sub(r"[\s.,_-]", "", value.casefold())
        if "(" in value:
            parts = [
                re.sub(r"[\s.,_-]", "", p.casefold())
                for p in re.split(r"[()]", value)
                if p.strip()
            ]
            brands = {aliases.get(p) for p in parts}
            if len(brands) == 1 and None not in brands:
                return list(brands)
        return [aliases.get(key, " ".join(value.split()).upper())] if value else []
    return None


def _parts(raw):
    # Do not split slashes inside a parenthetical condition.
    return re.split(r"\s*/\s*(?![^()]*\))|\n", text(raw))


def case_configurations(fields):
    by_key = {}
    common = {}
    common_conditions = []
    for field, axis in (("CPU 높이", "height"), ("GPU 크기", "length")):
        raw = fields.get(field, "")
        modes = re.search(
            rf"({NUMBER})\s*(?:슬롯|slots?)\s*(?:GPU\s*)?(?:구성|mode)", text(raw), re.I
        )
        parts = _parts(raw) if modes else [text(raw)]
        global_baffle = re.search(r"\(([^)]*배플[^)]*)\)\s*$", text(raw))
        for part in parts:
            mode = re.search(
                rf"({NUMBER})\s*(?:슬롯|slots?)\s*(?:GPU\s*)?(?:구성|mode)", part, re.I
            )
            if not mode and len(parts) > 1:
                mode = re.search(rf"({NUMBER})\s*(?:슬롯|slots?)", part, re.I)
            key = f"{float(mode[1]):g}슬롯" if mode else "기본 구성"
            number = length_mm(part, axis)
            if number is None and mode:
                # The mode prefix contains a slot number, never a millimetre value.
                number = length_mm(part[mode.end() :].lstrip(" :："), axis)
            if not mode and re.search(r"^.+(?:구성|mode)\s*:", part, re.I):
                # Unknown modes and independent lists do not establish compatible tuples.
                number = None
            if mode:
                row = by_key.setdefault(
                    key,
                    {
                        "label": key,
                        "num": {},
                        "tags": {"케이스 구성": [key]},
                        "conditions": [],
                    },
                )
                row["num"]["GPU 슬롯"] = float(mode[1])
                if number is not None:
                    row["num"][field] = number
            else:
                row = {"num": common, "tags": {}, "conditions": common_conditions}
                if number is not None:
                    common[field] = number
                if field == "GPU 크기":
                    for name, dimension in (
                        ("GPU 높이", "height"),
                        ("GPU 너비", "width"),
                    ):
                        n = length_mm(part, dimension)
                        if n is not None and re.search(AXES[dimension], part, re.I):
                            common[name] = n
                    slots = re.search(rf"({NUMBER})\s*(?:슬롯|slots?)", part, re.I)
                    if slots:
                        common["GPU 슬롯"] = float(slots[1])
            notes = re.findall(r"\(([^)]+)\)", part)
            notes.extend(
                re.findall(
                    r"(?:GPU\s*)?(?:배플|baffle)\s*(?:미포함|제외|포함|없음|included|excluded)",
                    part,
                    re.I,
                )
            )
            if field == "GPU 크기" and global_baffle:
                notes.append(global_baffle[1])
            row["conditions"].extend(n for n in notes if n not in row["conditions"])
    if not by_key:
        by_key["기본 구성"] = {
            "label": "기본 구성",
            "num": {},
            "tags": {"케이스 구성": ["기본 구성"]},
            "conditions": [],
        }
    slot_limit = re.fullmatch(
        rf"\s*(?:최대\s*)?({NUMBER})\s*(?:개|[ -]?슬롯|[ -]?slots?)?\s*",
        text(fields.get("PCIe 슬롯", "")),
        re.I,
    )
    if slot_limit and not any("GPU 슬롯" in r["num"] for r in by_key.values()):
        common["GPU 슬롯"] = float(slot_limit[1])
    for row in by_key.values():
        row["num"] = {**common, **row["num"]}
        row["conditions"] = list(
            dict.fromkeys([*common_conditions, *row["conditions"]])
        )
        if "GPU 슬롯" in row["num"]:
            row["num"]["PCIe 슬롯"] = row["num"]["GPU 슬롯"]
        baffle = " ".join(row["conditions"])
        if "배플" in baffle:
            row["tags"]["GPU 배플"] = [
                "미포함"
                if re.search("미포함|제외|없이", baffle)
                else "포함"
                if "포함" in baffle
                else "미확인"
            ]
    return list(by_key.values())


def prices(raw, field):
    value = text(raw)
    currencies = {"원": "KRW", "₩": "KRW", "US$": "USD", "€": "EUR", "£": "GBP"}
    amount = r"(?P<amount>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    currency = r"(?P<currency>KRW|USD|EUR|GBP|JPY|CNY|TWD|HKD|US\$|원|₩|€|£)"
    found = list(re.finditer(rf"{amount}\s*{currency}(?![A-Z])", value, re.I))
    if not found:
        found = list(re.finditer(rf"{currency}\s*{amount}", value, re.I))
    result = []
    for m in found:
        c = currencies.get(m["currency"].upper(), m["currency"].upper())
        basis = (
            "msrp"
            if re.search(r"MSRP|권장\s*(?:소비자|소매)가", value, re.I)
            else "launch"
            if field.startswith("출시")
            else "retail"
            if re.search("실구매|판매가", value)
            else "unknown"
        )
        date = re.search(r"\d{4}(?:[-년]\s*)\d{1,2}(?:[-월]\s*)\d{1,2}(?:일)?", value)
        result.append(
            {
                "amount": float(m["amount"].replace(",", "")),
                "currency": c,
                "basis": basis,
                "date": date[0] if date else None,
                "description": value,
                "field": f"price:{field}:{c}:{basis}",
            }
        )
    return result


def normalize_product(template, fields):
    prepared = dict(fields)
    result = {
        "num": {},
        "values": {},
        "tags": {},
        "display": {},
        "details": {},
        "prices": [],
        "configurations": [],
    }
    for field, raw in fields.items():
        tags = canonical_tags(field, raw, template)
        if tags is not None:
            result["tags"][field] = tags
            result["details"][field] = text(raw)
        if field in MEMORY_FIELDS:
            modules = re.findall(
                r"(?<![A-Z])(?:SO[ -]?DIMM|LRDIMM|RDIMM|UDIMM)(?![A-Z])",
                text(raw),
                re.I,
            )
            if modules:
                result["tags"]["메모리 모듈 규격"] = list(
                    dict.fromkeys(
                        "SO-DIMM"
                        if re.sub(r"[ -]", "", m).upper() == "SODIMM"
                        else m.upper()
                        for m in modules
                    )
                )
                prepared["메모리 모듈 규격"] = " / ".join(
                    result["tags"]["메모리 모듈 규격"]
                )
        if field in PRICE_FIELDS:
            result["prices"].extend(prices(raw, field))
            result["values"][field] = []
    for price in result["prices"]:
        key = price["field"]
        prepared[key] = f"{price['amount']:g} {price['currency']}"
        result["num"][key] = price["amount"]
        result["values"][key] = [price["amount"]]
    if template == "Case":
        rows = case_configurations(fields)
        result["configurations"] = rows
        for field in CONFIG_FIELDS:
            vals = sorted({r["num"][field] for r in rows if field in r["num"]})
            result["values"][field] = vals
            if vals:
                result["num"][field] = max(vals)
            else:
                result["num"].pop(field, None)
            tags = list(
                dict.fromkeys(t for r in rows for t in r["tags"].get(field, []))
            )
            if tags:
                result["tags"][field] = tags
                prepared[field] = " / ".join(tags)
            elif field in fields or vals:
                prepared[field] = (
                    " / ".join(f"{v:g}" for v in vals)
                    + (" 슬롯" if field in {"GPU 슬롯", "PCIe 슬롯"} else " mm")
                    if vals
                    else "미확인"
                )
                if len(rows) > 1 and vals:
                    unit = "슬롯" if field in {"GPU 슬롯", "PCIe 슬롯"} else "mm"
                    prepared[field] = " / ".join(
                        f"{r['label']}: {r['num'][field]:g} {unit}"
                        for r in rows
                        if field in r["num"]
                    )
            if field in fields:
                result["details"][field] = text(fields[field])
            if field in prepared:
                result["display"][field] = prepared[field]
        # Overall case dimensions have no inferred axis; keep the original description.
    if template == "GPU":
        raw = fields.get("크기", "")
        for key, axis in [
            ("GPU 길이", "length"),
            ("GPU 높이", "height"),
            ("GPU 너비", "width"),
        ]:
            n = length_mm(raw, axis)
            # A bare size does not identify all three axes.
            if n is not None and (
                axis == "length" or re.search(AXES[axis], text(raw), re.I)
            ):
                result["num"][key] = n
                result["values"][key] = [n]
                prepared[key] = f"{n:g} mm"
        slots = re.search(rf"({NUMBER})\s*(?:슬롯|slots?)", text(raw), re.I)
        if slots:
            result["num"]["GPU 슬롯"] = float(slots[1])
            prepared["GPU 슬롯"] = f"{float(slots[1]):g} 슬롯"
    result["fields"] = prepared
    return result
