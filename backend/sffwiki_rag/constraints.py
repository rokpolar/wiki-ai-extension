"""Evaluate dimensional constraints from source fields and verbatim question measurements."""

import math
import re
from collections import defaultdict

AXES = {
    "gpu_max_length": ("GPU 길이", {"length"}),
    "gpu_max_height": ("GPU 높이", {"height"}),
    "gpu_max_thickness": ("GPU 두께", {"thickness"}),
    "cpu_cooler_max_height": ("CPU 쿨러 높이", {"total_height"}),
}


DIMENSION_TERMS = {
    "length": r"길이|length|앞뒤\s*(?:공간|방향)",
    "height": r"높이|height",
    "thickness": r"두께|thickness",
}


def requested_dimensions(question):
    return {kind for kind, pattern in DIMENSION_TERMS.items() if re.search(pattern, question, re.I)}


def comparable_limit_ids(facts, question):
    """Offer only valid millimetre limits for explicitly requested dimensions."""
    requested = requested_dimensions(question)
    return [
        key
        for key, fact in (facts or {}).items()
        if fact.get("field", "").split(".")[-1] in AXES
        and (not requested or fact["field"].split("_")[-1] in requested)
        and fact.get("unit") == "mm"
        and type(fact.get("value")) in (int, float)
        and math.isfinite(fact["value"])
        and fact["value"] > 0
    ]


def measurement(span, question, unit_span=""):
    if (
        not isinstance(span, str)
        or not span
        or re.sub(r"\s+", "", span) not in re.sub(r"\s+", "", question)
    ):
        raise ValueError("measurement_span_missing")
    number = re.fullmatch(r"-?\d+(?:\.\d+)?", span)
    if number:
        if not re.search(r"(?<![A-Za-z0-9.])" + re.escape(span) + r"(?![A-Za-z0-9.])", question):
            raise ValueError("measurement_number_missing")
        unit = re.fullmatch(r"mm|밀리(?:미터)?|cm|센티미터", unit_span, re.I)
        if not unit or not re.search(
            r"(?<![A-Za-z])" + re.escape(unit_span) + r"(?![A-Za-z])", question, re.I
        ):
            raise ValueError("measurement_unit_missing")
        value = float(span) * (10 if unit_span.lower() in ("cm", "센티미터") else 1)
    else:
        matches = list(
            re.finditer(r"(?<![\d.])(-?\d+(?:\.\d+)?)\s*(mm|밀리(?:미터)?|cm|센티미터)", span, re.I)
        )
        if len(matches) != 1:
            raise ValueError("measurement_span_ambiguous")
        match = matches[0]
        value = float(match[1]) * (10 if match[2].lower() in ("cm", "센티미터") else 1)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("measurement_invalid")
    return value


def linked_configurations(facts):
    """Join split rows only when their named configuration and reciprocal limits agree."""
    modes = defaultdict(lambda: defaultdict(dict))
    for fact in facts.values():
        field = fact["field"].split(".")[-1]
        if field not in AXES:
            continue
        name, _, condition = fact.get("condition", "").partition(" / ")
        if name and condition:
            configuration = fact["field"].rsplit(".", 1)[0]
            modes[fact["evidence_id"], name][configuration][field] = fact

    def refers_to(row, other, axis, label):
        reference = next(iter(row.values()))["condition"].partition(" / ")[2]
        match = re.fullmatch(label + r"\s+최대\s+(\d+(?:\.\d+)?)\s*mm", reference.strip())
        target = other.get(axis, {})
        return bool(match and target.get("unit") == "mm" and float(match[1]) == target["value"])

    linked = {}
    for (evidence_id, name), configurations in modes.items():
        if len(configurations) != 2:
            continue
        first, second = sorted(configurations)
        left, right = configurations[first], configurations[second]
        if set(left) & set(right):
            continue
        if "cpu_cooler_max_height" not in left:
            left, right = right, left
        if refers_to(left, right, "gpu_max_thickness", "GPU 두께") and refers_to(
            right, left, "cpu_cooler_max_height", r"CPU 쿨러(?: 높이)?"
        ):
            linked[evidence_id, first] = linked[evidence_id, second] = (first, name)
    return linked


def evaluate_checks(checks, facts, question):
    if not isinstance(checks, list) or len(checks) > 32:
        raise ValueError("invalid_checks")
    results = []
    seen = set()
    linked = linked_configurations(facts)
    for check in checks:
        limit = facts.get(check["limit_fact_id"])
        if not limit or limit["field"].split(".")[-1] not in AXES:
            raise ValueError("unsupported_limit_field")
        field = limit["field"].split(".")[-1]
        if limit["unit"] != "mm" or type(limit["value"]) not in (int, float):
            raise ValueError("limit_unit_invalid")
        if not math.isfinite(limit["value"]) or limit["value"] <= 0:
            raise ValueError("limit_value_invalid")
        actual_id = check["actual_fact_id"]
        if actual_id:
            actual = facts.get(actual_id)
            if (
                not actual
                or actual["field"].split(".")[-1] not in AXES[field][1]
                or actual["unit"] != "mm"
                or type(actual["value"]) not in (int, float)
                or not math.isfinite(actual["value"])
                or actual["value"] <= 0
            ):
                raise ValueError("actual_field_or_unit_invalid")
            value = actual["value"]
            origin = {
                "fact_id": actual_id,
                "evidence_id": actual["evidence_id"],
                "product": actual["product"],
            }
        else:
            value = measurement(check["actual_span"], question, check.get("unit_span", ""))
            origin = {
                "question_span": check["actual_span"],
                "unit_span": check.get("unit_span", ""),
            }
        group = (limit["evidence_id"], limit["field"].rsplit(".", 1)[0])
        configuration, label = linked.get(group, (group[1], limit["condition"]))
        identity = (group[0], configuration, field)
        if identity in seen:
            raise ValueError("duplicate_axis_in_configuration")
        seen.add(identity)
        margin = round(limit["value"] - value, 6)
        results.append(
            {
                "product": limit["product"],
                "condition": limit["condition"],
                "configuration": group[1],
                "configuration_group": configuration,
                "configuration_label": label,
                "field": field,
                "axis": AXES[field][0],
                "actual": value,
                "limit": limit["value"],
                "margin": margin,
                "satisfied": margin >= 0,
                "limit_fact_id": limit["id"],
                "evidence_id": limit["evidence_id"],
                "actual_source": origin,
            }
        )
    return results


def dimension_verdicts(results, question=""):
    groups = defaultdict(list)
    for result in results:
        groups[(result["evidence_id"], result["configuration_group"])].append(result)
    axes = {result["axis"] for result in results}
    kinds = {result["field"].split("_")[-1] for result in results}
    unchecked = requested_dimensions(question) - kinds
    axes.update({"length": "GPU 길이", "height": "높이", "thickness": "GPU 두께"}[kind] for kind in unchecked)
    verdicts = []
    for (evidence_id, configuration), items in groups.items():
        missing = sorted(axes - {item["axis"] for item in items})
        verdicts.append({
            "evidence_id": evidence_id,
            "configuration": configuration,
            "label": items[0]["configuration_label"],
            "missing_axes": missing,
            "decision": (
                "fail" if any(not item["satisfied"] for item in items)
                else "unknown" if missing else "pass"
            ),
            "checks": items,
        })
    return verdicts


def render_checks(results, verdicts=None):
    if verdicts is None:
        verdicts = dimension_verdicts(results)
    lines = []
    for verdict in verdicts:
        items = verdict["checks"]
        first = items[0]
        lines.append(f"{first['product']} · {verdict['label'] or '문서 기본 조건'}")
        for item in items:
            status = (
                f"{item['margin']:g} mm 여유"
                if item["satisfied"]
                else f"{-item['margin']:g} mm 초과"
            )
            refs = {item["evidence_id"]}
            if "evidence_id" in item["actual_source"]:
                refs.add(item["actual_source"]["evidence_id"])
            citations = "".join(f"[{ref}]" for ref in sorted(refs))
            inferred = item["actual_source"].get("unit_span", "")
            unit_note = f" (질문의 {inferred} 단위 적용)" if inferred else ""
            lines.append(
                f"{item['axis']} {item['actual']:g} mm / 허용 {item['limit']:g} mm · {status}{unit_note} {citations}"
            )
        if verdict["decision"] == "pass":
            lines.append("비교한 치수 조건을 모두 충족합니다.")
        elif verdict["decision"] == "fail":
            lines.append("비교한 치수 조건을 함께 충족하지 못합니다.")
        if verdict["missing_axes"]:
            missing = ", ".join(verdict["missing_axes"])
            lines.append(f"이 구성에서 비교에 포함되지 않은 치수는 {missing}입니다.")
    if len(verdicts) > 1 and len({v["evidence_id"] for v in verdicts}) == 1:
        if passed := [v["label"] for v in verdicts if v["decision"] == "pass"]:
            lines.append("비교한 치수 조건을 모두 충족한 구성은 " + ", ".join(passed) + "입니다.")
        elif all(v["decision"] == "fail" for v in verdicts):
            lines.append("검사한 구성 중 비교한 치수 조건을 모두 만족하는 구성은 없습니다.")
    if (
        len({r["product"] for r in results}) > 1
        and len({r["axis"] for r in results}) == 1
        and len({r["actual"] for r in results}) == 1
        and not any(v["missing_axes"] for v in verdicts)
    ):
        best = max(r["margin"] for r in results)
        winners = sorted({r["product"] for r in results if r["margin"] == best})
        if best < 0:
            lines.append("비교한 모든 구성에서 해당 치수 한계를 초과합니다.")
        else:
            lines.append(
                f"비교한 구성 중 {results[0]['axis']} 여유가 가장 큰 제품은 {', '.join(winners)}이며 여유는 {best:g} mm입니다."
            )
    return "\n".join(lines)


def question_measurements(question, previous=None):
    """Enumerate source-backed measurement choices instead of asking for generated spans."""
    choices = {}
    units = r"mm|밀리(?:미터)?|cm|센티미터"
    for role, text in (("previous", previous or ""), ("current", question)):
        explicit = list(
            re.finditer(r"(?<![A-Za-z0-9.])(-?\d+(?:\.\d+)?)\s*(" + units + r")", text, re.I)
        )
        found = [
            (m.start(1), m[0], "", float(m[1]) * (10 if m[2].lower() in ("cm", "센티미터") else 1))
            for m in explicit
        ]
        reverse = list(
            re.finditer(r"(" + units + r")(?:로|단위로)\s*(-?\d+(?:\.\d+)?)", text, re.I)
        )
        found.extend(
            (
                m.start(2),
                m[2],
                m[1],
                float(m[2]) * (10 if m[1].lower() in ("cm", "센티미터") else 1),
            )
            for m in reverse
        )
        declared = {
            m[0] for m in re.finditer(r"(?<![A-Za-z])(?:" + units + r")(?![A-Za-z])", text, re.I)
        }
        if len(declared) == 1:
            unit = next(iter(declared))
            patterns = (
                r"(?<![A-Za-z0-9.])(-?\d+(?:\.\d+)?)\s*짜리",
                r"(?:길이|높이|두께)(?:는|은|가|이)?\s*(-?\d+(?:\.\d+)?)",
            )
            for pattern in patterns:
                for m in re.finditer(pattern, text):
                    pos = m.start(1)
                    if any(e.start() <= pos < e.end() for e in explicit + reverse):
                        continue
                    found.append(
                        (
                            pos,
                            m[1],
                            unit,
                            float(m[1]) * (10 if unit.lower() in ("cm", "센티미터") else 1),
                        )
                    )
        for pos, span, unit, value in found:
            if value <= 0 or not math.isfinite(value):
                continue
            label = re.search(
                r"(길이|높이|두께|\blength|\bheight|\bthickness)\s*(?:[은는이가:=]\s*)?$",
                text[max(0, pos - 25):pos],
                re.I,
            )
            axis = label[1].lower() if label else ""
            key = f"{role}:{pos}:{value:g}"
            choices[key] = {
                "id": key,
                "role": role,
                "actual_span": span,
                "unit_span": unit,
                "value_mm": value,
                "dimension": {"길이": "length", "높이": "height", "두께": "thickness"}.get(axis, axis),
                "context": text[max(0, pos - 25) : pos + 45],
            }
    return choices
