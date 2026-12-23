"""One display-format contract for product infoboxes.

Schema kinds stay in schema.py. This module only decides which visible strings
can be rewritten and how TemplateData/Page Forms should ask for them.
"""

from __future__ import annotations

import json
import re

import mwparserfromhell
from mwparserfromhell.nodes import Text

from app.products.infobox import configuration_params, template_params
from app.products.memory import sku_param
from app.products.schema import CATEGORIES
from app.products.values import (
    AMBIGUOUS_LIST_COMMA,
    AMBIGUOUS_LIST_COMMA_MESSAGE,
    ValueProblem,
    canonical_text,
    number_text,
    ssd_speed_sets,
)

_NUMBER = r"\d+(?:\.\d+)?"

# New device templates are edited with the same forms, but Cargo indexing stays
# manual until a compatibility review. Existing part templates are unchanged.
CARGO_DEFERRED = frozenset({"laptop", "minipc", "monitor", "tablet_pc"})


def specs_for_param(category: str, param: str) -> list[dict]:
    schema = CATEGORIES[category]
    found = []
    for section in ("fields", "configurations"):
        for spec in schema.get(section, {}).values():
            if spec.get("param") == param:
                found.append(spec)
    return found


def _quantity(unit: str) -> dict:
    return {"kind": "quantity", "unit": unit}


def _cores_threads(raw: str) -> str:
    match = re.fullmatch(r"(\d+)\s*코어\s*/\s*(\d+)\s*스레드", raw) or re.fullmatch(
        r"(\d+)\s*/\s*(\d+)", raw
    )
    if not match:
        raise ValueProblem("코어 수와 스레드 수를 각각 확인하세요. 예: 6 코어 / 12 스레드")
    cores, threads = int(match[1]), int(match[2])
    if threads < cores:
        raise ValueProblem("스레드 수가 코어 수보다 적으면 두 값을 묶지 않습니다.")
    # Existing pages and filters put a space before the Korean core/thread suffix. Unspaced input
    # normalizes to that form; the two numbers stay paired.
    return f"{cores} 코어 / {threads} 스레드"


def _gpu_memory(raw: str) -> str:
    match = re.fullmatch(rf"({_NUMBER})\s*GB\s+(\S+)", raw)
    if not match or re.search(rf"{_NUMBER}\s*GB", match[2]):
        raise ValueProblem("메모리 용량과 종류를 한 값으로 합치지 않습니다. 예: 16 GB GDDR6X")
    size = canonical_text(_quantity("GB"), match[1] + " GB")
    return f"{size} {match[2]}"


def _gpu_size(raw: str) -> str:
    found = {}
    for label in ("길이", "높이", "두께"):
        match = re.search(rf"{label}\s*({_NUMBER})\s*mm", raw)
        if match:
            found[label] = canonical_text(_quantity("mm"), f"{match[1]} mm")
    slot = re.search(rf"({_NUMBER})\s*슬롯", raw)
    slot_text = (
        canonical_text(_quantity("슬롯"), f"{slot[1]} 슬롯").replace(" 슬롯", "슬롯", 1)
        if slot
        else ""
    )
    consumed = raw
    for label in found:
        consumed = re.sub(rf"{label}\s*{_NUMBER}\s*mm", " ", consumed, count=1)
    if slot:
        consumed = re.sub(rf"{_NUMBER}\s*슬롯", " ", consumed, count=1)
    if re.search(r"\d", consumed) or not (found or slot_text):
        raise ValueProblem(
            "길이, 높이, 두께, 슬롯을 서로 바꾸거나 빠뜨린 숫자를 추정하지 않습니다."
        )
    parts = [f"{label} {found[label]}" for label in ("길이", "높이", "두께") if label in found]
    if slot_text:
        parts.append(slot_text)
    return ", ".join(parts)


def _ssd_speeds(raw: str) -> str:
    found = ssd_speed_sets(raw)
    if found is None or not found[0] or not found[1]:
        raise ValueProblem("읽기와 쓰기 속도를 각각 적으세요. 예: 읽기 7450 MB/s / 쓰기 6900 MB/s")
    return " / ".join(
        f"{label} " + " / ".join(number_text(n) for n in numbers) + " MB/s"
        for label, numbers in (("읽기", found[0]), ("쓰기", found[1]))
    )


def _labeled_measures(raw: str, allowed: tuple[str, ...]) -> str:
    rows = []
    for part in [item.strip() for item in raw.split(";") if item.strip()]:
        match = re.fullmatch(r"([^:()]+?)(?:\s*\(([^()]*)\))?\s*:\s*(.+)", part)
        if not match:
            raise ValueProblem("구성 이름과 측정값을 구분하세요.")
        name, condition, body = match[1].strip(), (match[2] or "").strip(), match[3]
        found = {}
        for label in allowed:
            hit = re.search(rf"{label}\s*({_NUMBER})\s*mm", body)
            if hit:
                found[label] = canonical_text(_quantity("mm"), f"{hit[1]} mm")
        leftover = body
        for label in allowed:
            leftover = re.sub(rf"{label}\s*{_NUMBER}\s*mm", " ", leftover, count=1)
        if not found or re.search(r"\d", leftover):
            raise ValueProblem("구성 안의 수치를 최댓값 하나로 합치지 않습니다.")
        shown = ", ".join(f"{label} {found[label]}" for label in allowed if label in found)
        prefix = name + (f" ({condition})" if condition else "")
        rows.append(f"{prefix}: {shown}")
    return "; ".join(rows)


def _cpu_power(raw: str) -> str:
    if raw.count("W") > 1 or re.search(r"\d\s*/\s*\d", raw):
        raise ValueProblem("TDP, PBP, MTP를 하나의 와트로 합치거나 출처 없이 추측하지 않습니다.")
    return canonical_text(_quantity("W"), raw)


def _sku_json(raw: str) -> str:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueProblem("SKU 사양은 조합별 JSON 배열이어야 합니다.") from exc
    if not isinstance(value, list) or any(
        not isinstance(item, dict) or "sku" not in item for item in value
    ):
        raise ValueProblem("SKU마다 sku와 그 조합의 용량, 속도, 타이밍을 함께 적으세요.")
    # Written as the generator writes it, with template delimiters and HTML escaped.
    return sku_param(value)


_COMPOSITES = {
    ("cpu", "코어/스레드"): _cores_threads,
    ("modt", "코어/스레드"): _cores_threads,
    ("cpu", "TDP"): _cpu_power,
    ("gpu", "메모리"): _gpu_memory,
    ("gpu", "크기"): _gpu_size,
    ("ssd", "읽기/쓰기 속도"): _ssd_speeds,
    ("case", "CPU 높이"): lambda raw: _labeled_measures(raw, ("최대",)),
    ("case", "GPU 크기"): lambda raw: _labeled_measures(raw, ("길이", "두께")),
    ("ram", "SKU 사양"): _sku_json,
    ("ssd", "SKU 사양"): _sku_json,
}


def canonical_param(category: str, param: str, raw: str) -> str:
    """Standard display for one infobox parameter, or an error when meaning is unclear."""
    text = " ".join(raw.split())
    if param in {"이름", "버전", "제조사", "정규화 사양", "문서 상태"}:
        return text
    if param == "사진":
        if re.search(r"https?://|\[\[", text):
            raise ValueProblem("사진에는 검증된 위키 파일명만 넣습니다.")
        return text
    parser = _COMPOSITES.get((category, param))
    if parser:
        return parser(text)
    specs = specs_for_param(category, param)
    # A dash between numbers outside a condition is a measured range. In a name (DDR5-5200,
    # Mini-ITX) or a condition such as (20-40%) it is text.
    if any(
        spec["kind"] == "list"
        and spec["item"]["kind"] in {"quantity", "integer"}
        and re.search(r"\d\s*[–—-]\s*\d", re.sub(r"\([^()]*\)", "", text))
        for spec in specs
    ):
        raise ValueProblem("범위로 적힌 측정값을 여러 개의 독립 수치로 나누지 않습니다.")
    if any(spec["kind"] == "list" for spec in specs) and AMBIGUOUS_LIST_COMMA.search(text):
        raise ValueProblem(AMBIGUOUS_LIST_COMMA_MESSAGE)
    sets = [spec for spec in specs if spec["kind"] == "number_set"]
    singles = [spec for spec in specs if spec["kind"] == "quantity"]
    if len(specs) > 1:
        if "/" in text and len(sets) == 1:
            return canonical_text(sets[0], text)
        if "/" not in text and len(singles) == 1:
            return canonical_text(singles[0], text)
        raise ValueProblem("별도 목록의 순서로 존재하지 않는 용량, 속도 조합을 만들지 않습니다.")
    if len(specs) == 1:
        return canonical_text(specs[0], text)
    raise ValueProblem("이 칸은 제품 스키마의 표준 필드가 아닙니다.")


def rewrite_normalizable(node, category: str) -> list[dict]:
    """Rewrite display text when the structured meaning round-trips.

    Values with markup or line breaks (references, links, lists, tables) and values that
    cannot be read stay as written.
    """
    changes = []
    for param in template_params(category):
        if not node.has(param):
            continue
        raw = str(node.get(param).value).strip()
        if not raw or "\n" in raw or not plain_markup(raw):
            continue
        try:
            shown = canonical_param(category, param, raw)
        except (ValueProblem, KeyError, TypeError):
            continue
        if shown == raw:
            continue
        node.get(param).value = shown
        changes.append({"param": param, "before": raw, "after": shown, "status": "format_only"})
    return changes


def plain_markup(text) -> bool:
    """True when the text is only plain text: no comment, tag, link or template.

    Pass a parsed parameter name as is: reparsed alone, a leading `#` reads as a list.
    """
    nodes = text.nodes if hasattr(text, "nodes") else mwparserfromhell.parse(str(text)).nodes
    return all(isinstance(node, Text) for node in nodes)


# MediaWiki starts a list, indent or table only at the beginning of a line.
_BLOCK_START = ("*", "#", ":", ";", "{|")


def lay_out(node, category: str) -> None:
    """Write the infobox in the category's parameter order, one `|name=value` per line.

    Parameters outside that order follow in their written order; empty ones are dropped.
    Configuration parameters keep their written order among their own slots, because
    configurations are numbered by it. Values and the template name keep their text.
    An infobox with a positional parameter
    or a name containing markup is left as written, because moving it can change which
    value MediaWiki uses. Callers reject duplicate parameters first.
    """
    if not all(p.showkey and plain_markup(p.name) for p in node.params):
        return
    values = {str(p.name).strip(): str(p.value).strip() for p in node.params}
    order = template_params(category)
    numbered = configuration_params(category)
    written = iter([name for name, value in values.items() if name in numbered and value])
    names = [next(written) if name in numbered else name for name in order if values.get(name)]
    names += [name for name, value in values.items() if name not in order and value]
    body = "".join(
        f"\n|{name}=" + ("\n" if values[name].startswith(_BLOCK_START) else "") + values[name]
        for name in names
    )
    fresh = mwparserfromhell.parse("{{" + str(node.name).strip() + body + "\n}}")
    template = fresh.filter_templates(recursive=False)[0]
    kept = {str(p.name).strip(): str(p.value).strip() for p in template.params}
    if kept != {name: values[name] for name in names}:
        # Moving a value joined markup across parameters, e.g. an unclosed comment.
        return
    node.name = template.name
    node.params[:] = template.params


def templatedata_type(spec: dict) -> str:
    # Unit-bearing and Korean date strings are not MediaWiki number/date/boolean values.
    if spec.get("unit") or spec["kind"] in {
        "quantity",
        "integer",
        "number_set",
        "dimensions",
        "date",
        "price",
        "warranty",
        "bool",
        "enum",
    }:
        return "line"
    return "line"


def suggested_values(spec: dict) -> list[str]:
    if spec["kind"] == "bool":
        return ["예", "아니요", "해당 없음"]
    if spec["kind"] == "enum":
        return [spec.get("labels", {}).get(choice, choice) for choice in spec["choices"]]
    return []


def form_input(category: str, param: str) -> str:
    if param in {"정규화 사양", "문서 상태"}:
        return "hidden"
    if param == "버전":
        return "text|placeholder=Rev. B|tooltip=하드웨어 버전이 둘 이상일 때만 씁니다. 버전마다 인포박스를 하나씩 둡니다."
    if param == "사진":
        return "text|placeholder=Processor-photo.jpg|tooltip=위키 파일명만 입력합니다. URL은 쓸 수 없습니다."
    if param == "SKU 사양":
        return "textarea|tooltip=SKU마다 sku와 그 조합의 용량, 속도, 타이밍을 한 객체에 적습니다."
    specs = specs_for_param(category, param)
    if len(specs) != 1:
        return "text|tooltip=조건과 값을 함께 적습니다. 서로 다른 구성의 최댓값을 합치지 않습니다."
    spec = specs[0]
    if spec["kind"] == "enum":
        values = ",".join(suggested_values(spec))
        return f"dropdown|values={values}"
    if spec["kind"] == "bool":
        return "dropdown|values=예,아니요,해당 없음"
    if spec["kind"] in {"quantity", "integer", "number_set", "date", "price", "warranty"}:
        unit = spec.get("unit") or ""
        hint = f"단위 {unit}를 포함한 표준 표기" if unit else "표준 표기"
        return f"text|tooltip={hint}"
    return "text"


def classify_display(category: str, param: str, raw: str) -> dict:
    row = {"param": param, "before": raw, "after": raw, "status": "preserved"}
    if "<ref" in raw.casefold() or "[[" in raw:
        row["status"] = "preserved_reference"
        return row
    if param in {"이름", "버전", "제조사", "정규화 사양", "문서 상태"}:
        return row
    try:
        shown = canonical_param(category, param, raw)
    except (ValueError, KeyError, TypeError) as exc:
        row["status"] = "unresolved"
        row["message"] = str(exc)
        return row
    if shown != raw.strip():
        row.update(after=shown, status="format_only")
    else:
        row["status"] = "already_standard"
    return row
