"""Read the rows of a product infobox into typed facts, the one reader validation, reading a
page back and draft linking share. Only lossless, explicit forms become facts; a row a reader
of the page would read differently is an issue, never a guess.
"""

import re
from decimal import Decimal
from typing import Any

import mwparserfromhell
from mwparserfromhell.nodes import Text

import app.core.hashing as hashing
from app.products.infobox import NON_SPEC_PARAMS
from app.products.memory import SKU_PARAM, load_sku_rows
from app.products.record import CORE_FIELDS
from app.products.schema import CATEGORIES
from app.products.values import (
    AMBIGUOUS_LIST_COMMA,
    AMBIGUOUS_LIST_COMMA_MESSAGE,
    ValueProblem,
    facts_equal,
    parse,
    render,
    split_list,
    ssd_speed_sets,
)

NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"


def issue(code, message, *, field="", source_ids=None, question="", choices=None):
    value = dict(code=code, message=message, field=field, source_ids=source_ids or [])
    value["issue_id"] = hashing.digest(value)[:24]
    if question:
        value.update(
            question=question,
            choices=choices or [],
            decision_is_not_evidence=True,
        )
    return value


def choice(label, impact, effect, **details):
    return {"label": label, "impact": impact, "effect": effect, **details}


JUDGMENT = [
    choice(
        "이 범위로 작성",
        "선택한 대상과 서술 범위만 후보에 남기고 다시 검증합니다. 선택은 사실, 이미지 권리, 쓰기 승인이 아닙니다.",
        "narrow_scope",
    ),
    choice(
        "다른 대상을 지정",
        "현재 후보는 게시하지 않고 대상을 다시 준비합니다.",
        "change_target",
    ),
]

SPLIT = [
    choice(
        "조건, 버전을 나눠 서술",
        "값을 합치거나 최댓값만 남기지 않고 범위별로 다시 검증합니다.",
        "split_conditions",
    ),
    choice(
        "이 주장을 후보에서 제외",
        "확인되지 않은 값을 빼고 다시 검증합니다. 제외는 사실 증명이 아닙니다.",
        "omit_claim",
    ),
]

CORE_CONFLICT_CHOICES = [
    SPLIT[0],
    choice("근거를 더 확인", "모델, 출처 충돌을 해결할 때까지 게시하지 않습니다.", "research_more"),
]

COMPOSITE_PARAMS = {"메모리", "크기", "읽기/쓰기 속도", "코어/스레드"}


def ask(code, message, question, *, field="", source_ids=None, choices=None):
    return issue(
        code,
        message,
        field=field,
        source_ids=source_ids,
        question=question,
        choices=choices or JUDGMENT,
    )


def plain(value):
    code = mwparserfromhell.parse(value)
    # Innermost first, so removing an outer reference never detaches an inner one.
    for tag in reversed(code.filter_tags()):
        if str(tag.tag).strip().casefold() == "ref":
            code.remove(tag)
    return code.strip_code().strip()


TEMPLATE_IN_VALUE = (
    "틀, 태그, 여러 줄이 들어간 값은 구조화 사양으로 읽지 않습니다. 한 줄의 텍스트로 적으세요."
)

_KEPT_MARKUP = {"''", "'''"}


def without_refs(value):
    code = mwparserfromhell.parse(value)
    for tag in reversed(code.filter_tags()):
        if str(tag.tag).strip().casefold() == "ref":
            code.remove(tag)
    for template in code.filter_templates(recursive=False):
        if str(template.name).strip() == "!":
            code.replace(template, "|")
    return code


_LINE_TAGS = {"br", "li", "dt", "dd"}


def readable(value, *, lines=False):
    """Plain text of a typed value, or None when stripping markup would lose part of it:
    a template or parameter keeps text in arguments, and a tag such as <math> renders
    from text strip_code drops. Bold and italic stay. A line break, <br> or list bullet
    is a boundary: free text (lines=True) keeps it as "; ", other kinds refuse it.
    """
    code = without_refs(value)
    tags = code.filter_tags()
    allowed = _KEPT_MARKUP | (_LINE_TAGS if lines else set())
    if (
        code.filter_templates()
        or code.filter_arguments()
        or (not lines and "\n" in str(code).strip())
        or any(
            tag.wiki_markup not in _KEPT_MARKUP and str(tag.tag).strip().lower() not in allowed
            for tag in tags
        )
    ):
        return None
    for tag in tags:
        if str(tag.tag).strip().lower() == "br":
            code.replace(tag, "\n")
    rows = [" ".join(row.split()) for row in code.strip_code().splitlines()]
    return "; ".join(row for row in rows if row)


def list_items(value):
    """List items split outside brackets; links and other markup stay inside one item."""
    nodes = without_refs(value).nodes
    return split_list([(str(node), isinstance(node, Text)) for node in nodes], ",;")


def parse_fact(text, spec):
    """Only lossless, explicit forms. Never guess axes, modes or SKU combinations."""
    raw = text
    text = readable(text, lines=spec["kind"] == "text")
    if text is None:
        raise ValueError(TEMPLATE_IN_VALUE)
    if text in {"", "미상", "알 수 없음", "unknown"}:
        return {"state": "unknown"}
    if text == "해당 없음":
        return {"state": "not_applicable"}
    kind = spec["kind"]
    if kind == "text":
        return {"value": " ".join(text.split())}
    condition = ""
    context = re.fullmatch(r"(.*?)\s+\(([^()]*)\)", text)
    if context and kind not in {"dimensions", "price", "warranty", "list"}:
        text, condition = context.groups()
    result: dict[str, Any] = {}
    if kind in {"quantity", "integer"}:
        m = re.fullmatch(rf"({NUMBER})\s*{re.escape(spec.get('unit', ''))}", text)
        larger = spec.get("larger_unit") if kind == "quantity" else None
        big = larger and re.fullmatch(rf"({NUMBER})\s*{re.escape(larger[0])}", text, re.IGNORECASE)
        if not m and not big:
            raise ValueError("값과 정확한 단위를 써 주세요.")
        # A larger unit is an exact, maker-defined scale (1 TB = 1000 GB).
        value = float(Decimal(big[1]) * Decimal(larger[1])) if big else float(m[1])
        if kind == "integer" and not value.is_integer():
            raise ValueError("정수가 필요합니다.")
        result = {"value": int(value) if value.is_integer() else value}
        if spec.get("unit"):
            result["unit"] = spec["unit"]
    elif kind == "enum":
        matches = [
            v
            for v in spec["choices"]
            if text.casefold() in {v.casefold(), spec.get("labels", {}).get(v, v).casefold()}
        ]
        if len(matches) != 1:
            raise ValueError(
                "허용된 표시값: "
                + ", ".join(spec.get("labels", {}).get(v, v) for v in spec["choices"])
            )
        result = {"value": matches[0]}
    elif kind == "bool":
        if text not in {"예", "아니요"}:
            raise ValueError("예 또는 아니요를 써 주세요.")
        result = {"value": text == "예"}
    elif kind == "date":
        m = re.fullmatch(r"(\d{4})(?:년\s*|-)(\d{1,2})(?:(?:월\s*|-)(\d{1,2})일?)?월?", text)
        if m:
            result = {"value": f"{m[1]}-{int(m[2]):02d}" + (f"-{int(m[3]):02d}" if m[3] else "")}
        else:
            result = {"value": text.removesuffix("년")}
    elif kind == "dimensions":
        axes = spec["axes"]
        m = re.fullmatch(
            rf"(.+?)\s*{re.escape(spec['unit'])}\s*\(([^()]+)\)(?:\s*\(([^()]*)\))?", text
        )
        if not m or tuple(re.split(r"[×xX]", m[2])) != tuple(axes):
            raise ValueError("축을 명시하세요. 예: 100 × 200 × 300 mm (W×D×H)")
        numbers = re.split(r"\s*[×xX]\s*", m[1])
        if len(numbers) != len(axes) or any(not re.fullmatch(NUMBER, n) for n in numbers):
            raise ValueError("각 축의 값이 필요합니다.")
        result = {
            "axes": {a: float(n) for a, n in zip(axes, numbers, strict=False)},
            "unit": spec["unit"],
        }
        condition = m[3] or ""
    elif kind == "number_set":
        m = re.fullmatch(rf"(.+?)\s*{re.escape(spec['unit'])}", text)
        values = re.split(r"\s*/\s*", m[1]) if m else []
        if not values or any(not re.fullmatch(NUMBER, n) for n in values):
            raise ValueError("값 목록과 단위가 필요합니다.")
        result = {
            "items": [int(n) if float(n).is_integer() else float(n) for n in values],
            "unit": spec["unit"],
        }
    elif kind == "list":
        if AMBIGUOUS_LIST_COMMA.search(text):
            raise ValueError(AMBIGUOUS_LIST_COMMA_MESSAGE)
        result = {"items": [parse_fact(item, spec["item"]) for item in list_items(raw)]}
    elif kind == "warranty":
        m = re.fullmatch(rf"({NUMBER})년(?:\s*\(([^()]*)\))?", text)
        if not m:
            raise ValueError("보증 기간과 지역/조건을 명시하세요.")
        result = {"years": float(m[1]), **({"condition": m[2]} if m[2] else {})}
    elif kind == "price":
        # The shared reader, so the server's own display form (2022년 1월, 1,000) reads back.
        try:
            result = parse(spec, text)
        except ValueProblem as exc:
            raise ValueError(f"{exc} 예: 100 USD (US, 2026-10)") from exc
    else:
        raise ValueError("구성 조건을 명시하여 값을 분리해 주세요.")
    if condition:
        result["condition"] = condition
    if "condition" in result:
        result["condition"] = " ".join(result["condition"].split())
    render(spec, result)  # Reuse the shared numeric/date/unit rules.
    return result


def target_ids(sources, target):
    return [
        s["source_id"]
        for s in sources
        if target in s.get("targets", []) or "document" in s.get("targets", [])
    ]


def ref_key(tag) -> tuple[str, str]:
    """A reference's (group, name), as MediaWiki tells references apart. An ungrouped
    reference is group "", and only its name can name a source.
    """

    def attribute(key):
        return next(
            (str(a.value).strip() for a in tag.attributes if str(a.name).strip().casefold() == key),
            "",
        )

    return attribute("group"), attribute("name")


def cited(fragment, sources):
    found = []
    for tag in fragment.filter_tags(matches=lambda node: str(node.tag).strip().casefold() == "ref"):
        group, name = ref_key(tag)
        name = "" if group else name
        content = str(tag.contents or "")
        urls = {
            str(link.url).strip()
            for link in mwparserfromhell.parse(content).filter_external_links()
        }
        for source in sources:
            evidence = source.get("evidence") or ""
            if source.get("source_id") and (
                source["source_id"] == name
                or (source.get("url") and source["url"] in urls)
                or (evidence and evidence in content)
            ):
                found.append(source["source_id"])
    return found


def linked(sources, target, raw=""):
    ids = target_ids(sources, target)
    if raw and "<ref" in str(raw).casefold():
        ids.extend(cited(mwparserfromhell.parse(str(raw)), sources))
    return list(dict.fromkeys(ids))


def normalize_conflicts(conflicts, schema, category, node, params, values, errors):
    """Map conflict fields to schema keys; drop optional conflicting values from the infobox."""
    normalized_conflicts = []
    for conflict in conflicts:
        if not isinstance(conflict, dict) or not isinstance(conflict.get("field"), str):
            errors.append(issue("invalid_conflict", "충돌 항목에 field와 출처가 필요합니다."))
            continue
        field = conflict["field"].removeprefix("fields.")
        key = next((k for k, s in schema["fields"].items() if s.get("param") == field), field)
        if {**conflict, "field": key} in normalized_conflicts:
            # A retained conflict already names the schema key the caller named by label.
            continue
        normalized_conflicts.append({**conflict, "field": key})
        if conflict.get("severity") == "optional" and key not in CORE_FIELDS.get(category, set()):
            param = schema["fields"].get(key, {}).get("param")
            if param and node.has(param):
                node.remove(param)
                params.pop(param, None)
                values.pop(param, None)
    return normalized_conflicts


def _parse_composites(category, values, schema, sources, fields, errors):
    """Composite display parameters are parsed explicitly rather than taking a maximum."""
    if category == "gpu":
        if "메모리" in values:
            m = re.fullmatch(rf"({NUMBER})\s*GB\s+(.+)", readable(values["메모리"]) or "")
            if m:
                ids = linked(sources, "infobox:메모리", values["메모리"])
                fields.update(
                    memory_size={"value": float(m[1]), "unit": "GB", "source_ids": ids},
                    memory_type={"value": m[2], "source_ids": ids},
                )
                values.pop("메모리")
        if "크기" in values:
            chunks = [c.strip() for c in (readable(values["크기"]) or "").split(",")]
            parsed = {}
            for chunk in chunks:
                for key, label, unit in (
                    ("length", "길이", "mm"),
                    ("height", "높이", "mm"),
                    ("thickness", "두께", "mm"),
                    ("slot_width", "", "슬롯"),
                ):
                    m = re.fullmatch(rf"{label}\s*({NUMBER})\s*{unit}", chunk)
                    if m:
                        parsed[key] = {
                            "value": float(m[1]),
                            "unit": unit,
                            "source_ids": linked(sources, "infobox:크기", values["크기"]),
                        }
                        break
            if len(parsed) == len(chunks):
                fields.update(parsed)
                values.pop("크기")
        if "TDP" in values:
            if values["TDP"].startswith("칩 TDP "):
                raw_tdp = values.pop("TDP")
                try:
                    fields["chip_tdp"] = {
                        **parse_fact(raw_tdp.removeprefix("칩 TDP "), schema["fields"]["chip_tdp"]),
                        "source_ids": linked(sources, "infobox:TDP", raw_tdp),
                    }
                except ValueError as exc:
                    errors.append(issue("unparsed_infobox_value", str(exc), field="TDP"))
            else:
                values["TDP"] = values["TDP"].removeprefix("보드 전력 ")
    if category == "ssd" and "읽기/쓰기 속도" in values:
        text = readable(values["읽기/쓰기 속도"]) or ""
        found = ssd_speed_sets(text)
        if found is not None:
            for single, many, numbers in (
                ("read_speed", "read_speeds", found[0]),
                ("write_speed", "write_speeds", found[1]),
            ):
                if not numbers:
                    continue
                ids = linked(sources, "infobox:읽기/쓰기 속도", values["읽기/쓰기 속도"])
                if len(numbers) == 1:
                    # One value is stored as before this list form existed.
                    fields[single] = {"value": float(numbers[0]), "unit": "MB/s", "source_ids": ids}
                else:
                    fields[many] = {"items": numbers, "unit": "MB/s", "source_ids": ids}
            values.pop("읽기/쓰기 속도")
    if "코어/스레드" in CATEGORIES[category]["infobox"] and "코어/스레드" in values:
        text = readable(values["코어/스레드"]) or ""
        m = re.fullmatch(r"(\d+)\s*(?:코어)?\s*/\s*(\d+)\s*(?:스레드)?", text)
        # A count alone names what it counts, as the generator writes it.
        alone = re.fullmatch(r"(\d+)\s*(코어|스레드)", text)
        if alone:
            groups = (alone[1], None) if alone[2] == "코어" else (None, alone[1])
        if m or alone:
            for key, value in zip(("cores", "threads"), m.groups() if m else groups, strict=False):
                if value is None:
                    continue
                fields[key] = {
                    "value": int(value),
                    "source_ids": linked(sources, "infobox:코어/스레드", values["코어/스레드"]),
                }
            values.pop("코어/스레드")


_STATED = {"value", "items", "amount", "axes", "years", "state"}


def _stated(stored, parsed):
    """The part of a stored fact its row speaks to: what the row states, every keys's
    value and items, and nothing the row leaves out (a hidden condition, a unit the
    normalizer adds later, sources). Items are trimmed the same way, pair by pair.
    """
    if not isinstance(stored, dict) or not isinstance(parsed, dict):
        return stored
    out = {
        key: value
        for key, value in stored.items()
        if key != "condition" and (key in parsed or key in _STATED)
    }
    if isinstance(out.get("items"), list) and isinstance(parsed.get("items"), list):
        pairs = zip(out["items"], parsed["items"], strict=False)
        out["items"] = [_stated(a, b) for a, b in pairs] + out["items"][len(parsed["items"]) :]
    return out


def states_same(stored, parsed):
    """Whether a stored fact says what its visible row says. What the row does not show
    stays hidden metadata, as sources do.
    """
    if parsed.get("condition") and parsed.get("condition") != stored.get("condition"):
        return False
    parsed = {k: v for k, v in parsed.items() if k != "condition"}
    return facts_equal(_stated(stored, parsed), parsed)


def same_configurations(stored, parsed):
    """Whether the stored configurations say what the visible rows say."""
    stored = {(c.get("name"), c.get("condition", "")): c for c in stored}
    if set(stored) != set(parsed):
        return False
    return all(
        set(stored[scope]) == set(config)
        and all(
            states_same(stored[scope][key], value)
            for key, value in config.items()
            if key not in {"name", "condition"}
        )
        for scope, config in parsed.items()
    )


def _parse_configurations(param, raw, conditional, sources, configs, errors, questions):
    """Values written per configuration, e.g. '기본 (측판 장착): 최대 70 mm; ...'."""
    # References go first: a citation's own semicolons must not start a configuration.
    for text in str(without_refs(raw)).split(";"):
        shown = readable(text)
        if shown is None:
            errors.append(issue("unparsed_infobox_value", TEMPLATE_IN_VALUE, field=param))
            continue
        m = re.fullmatch(r"\s*([^:()]+)(?:\s*\(([^()]*)\))?\s*:\s*(.+)", shown)
        if not m:
            errors.append(
                issue(
                    "configuration_scope_required",
                    "구성을 구분하세요. 예: 기본 (측판 장착): 최대 70 mm",
                    field=param,
                )
            )
            continue
        name = m[1].strip()
        config = {"name": name, "condition": (m[2] or "").strip()}
        remainder = m[3]
        for key, spec in conditional:
            label = {
                "cpu_cooler_max_height": "최대",
                "gpu_max_length": "길이",
                "gpu_max_thickness": "두께",
            }.get(key, "")
            part = re.search(
                rf"(?:^|,\s*){label}\s*({NUMBER}\s*{re.escape(spec.get('unit', ''))})",
                remainder,
            )
            if part:
                config[key] = {
                    **parse_fact(part[1], spec),
                    "source_ids": linked(sources, "infobox:" + param, raw),
                }
                remainder = remainder.replace(part.group(0), " ", 1)
        if remainder.strip(" ,"):
            # Anything left unread, a number or a qualifier such as (측판 제거 시), would be
            # dropped from the stored configuration.
            errors.append(
                issue(
                    "composite_value_unresolved",
                    "구성 안의 여러 값을 최댓값으로 합치거나 조건을 지우지 않습니다.",
                    field=param,
                )
            )
        elif not any(key in config for key, _ in conditional):
            errors.append(
                issue(
                    "unparsed_configuration",
                    "구성의 단위와 항목을 확인하세요.",
                    field=param,
                )
            )
        else:
            scope = (name, config["condition"])
            previous = configs.get(scope, {})
            for key in previous.keys() & config.keys() - {"name", "condition"}:
                if previous[key] != config[key]:
                    questions.append(
                        ask(
                            "configuration_spec_conflict",
                            "같은 구성, 조건의 사양이 충돌합니다.",
                            "구성, 조건 또는 출처를 어떻게 구분할까요?",
                            field=param,
                            choices=CORE_CONFLICT_CHOICES,
                        )
                    )
            configs[scope] = {**previous, **config}


def _parse_params(category, values, schema, sources, fields, configs, errors, questions, warnings):
    """Typed facts for each remaining visible infobox parameter."""
    for param, raw in values.items():
        matches = [(k, spec) for k, spec in schema["fields"].items() if spec.get("param") == param]
        conditional = [
            (k, spec)
            for k, spec in schema.get("configurations", {}).items()
            if spec.get("param") == param
        ]
        if not matches and conditional:
            _parse_configurations(param, raw, conditional, sources, configs, errors, questions)
            continue
        if not matches:
            if param in COMPOSITE_PARAMS:
                errors.append(
                    issue(
                        "composite_value_unresolved",
                        "단위, 구성 조건을 지우거나 여러 값의 최댓값으로 합치지 않습니다. 표시된 값 전체를 나눠 적으세요.",
                        field=param,
                    )
                )
            else:
                # Unsupported visible data stays in the article; it cannot silently enter typed indexing.
                warnings.append(
                    issue(
                        "unmapped_infobox_value",
                        "구조화하지 못한 값을 원문으로 보존합니다.",
                        field=param,
                    )
                )
            continue
        if category == "ram" and param in {"용량", "동작 클럭"}:
            matches = [(k, s) for k, s in matches if s["kind"] == "number_set"]
        elif category == "ssd" and param in {"용량", "내구성"}:
            # A family's list of capacities (1000 / 2000 GB) is a set; one value stays a quantity.
            # Outside a parenthetical: 2000 GB (PCIe 4.0/5.0) is one capacity.
            shown = re.sub(r"\([^)]*\)", "", readable(raw) or "")
            listed = re.search(rf"{NUMBER}\s*/\s*{NUMBER}", shown)
            wanted = "number_set" if listed else "quantity"
            matches = [(k, s) for k, s in matches if s["kind"] == wanted]
        for key, spec in matches:
            try:
                fact = parse_fact(raw.removeprefix("전체 ") if key == "total_height" else raw, spec)
                fact["source_ids"] = linked(sources, "infobox:" + param, raw)
                if key in fields and fields[key].get("value") != fact.get("value"):
                    questions.append(
                        ask(
                            "core_spec_conflict",
                            "같은 사양의 값이 다릅니다.",
                            "출처의 모델, 버전, 조건 중 어떤 차이인지 확인해 주세요.",
                            field=param,
                            choices=CORE_CONFLICT_CHOICES,
                        )
                    )
                fields[key] = fact
            except (ValueError, ValueProblem, KeyError, TypeError) as exc:
                errors.append(issue("unparsed_infobox_value", str(exc), field=param))


def parse_skus(params, sources, skus, errors):
    """Explicit SKU rows from the infobox replace the retained ones."""
    if not params.get(SKU_PARAM):
        return skus
    skus = load_sku_rows(params[SKU_PARAM])
    if skus is None:
        errors.append(
            issue("invalid_skus", "SKU 사양에는 조합별 JSON 배열을 사용하세요.", field="SKU 사양")
        )
        skus = []
    for sku in skus:
        sku["source_ids"] = linked(sources, "infobox:" + SKU_PARAM, params[SKU_PARAM])
    return skus


def read_rows(node, category, params, sources, conflicts, errors, questions, warnings):
    """Typed facts and configurations stated by the visible rows of one infobox, and the
    conflicts as the schema keys name them. An optional conflicting value leaves the row.
    """
    fields: dict[str, Any] = {}
    configs: dict[tuple[str, str], dict[str, Any]] = {}
    schema = CATEGORIES[category]
    values = {k: v for k, v in params.items() if k not in NON_SPEC_PARAMS and v}
    normalized_conflicts = normalize_conflicts(
        conflicts, schema, category, node, params, values, errors
    )
    _parse_composites(category, values, schema, sources, fields, errors)
    _parse_params(category, values, schema, sources, fields, configs, errors, questions, warnings)
    return fields, configs, normalized_conflicts
