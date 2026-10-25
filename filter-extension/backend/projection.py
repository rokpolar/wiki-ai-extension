"""Decode the neutral typed projection; never guess units from model numbers."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

CONTRACT = json.loads(Path(__file__).with_name("product_projection.json").read_text())
PARAMETER = CONTRACT["parameter"]
HIDDEN_FIELDS = {
    PARAMETER,
    "SKU 사양",
    "테스트 문서",
    "filter_test",
    "문서 상태",
    "document_status",
}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def read_projection(fields):
    raw = fields.get(PARAMETER, "")
    if not isinstance(raw, str) or len(raw) > 1000000:
        return None
    raw = raw.strip()
    if not raw:
        return None
    if raw.startswith("<nowiki>") and raw.endswith("</nowiki>"):
        raw = raw[8:-9]
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != CONTRACT["version"]
    ):
        return None
    if (
        not isinstance(data.get("category"), str)
        or data["category"] not in CONTRACT["categories"]
    ):
        return None
    if not isinstance(data.get("fields"), dict) or not isinstance(
        data.get("configurations", []), list
    ):
        return None
    keys = data.get("display_fields")
    if (
        not isinstance(keys, list)
        or not keys
        or not all(isinstance(key, str) for key in keys)
        or len(set(keys)) != len(keys)
        or PARAMETER in keys
    ):
        return None
    definitions = CONTRACT["categories"][data["category"]]
    displayed = {
        spec["param"].split(".", 1)[0]
        for section in ("fields", "configurations")
        for spec in definitions[section].values()
        if spec.get("param") and not spec["param"].startswith("@")
    }
    if any(fields.get(key, "").strip() and key not in keys for key in displayed):
        return None
    display = {key: fields.get(key, "") for key in keys}
    digest = hashlib.sha256(
        json.dumps(display, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    if digest != data.get("display_hash"):
        return None
    return data


def is_test_document(fields, text):
    statuses = {"test", "sandbox", "테스트", "시험"}
    if any(
        fields.get(key, "").strip().casefold() in statuses
        for key in ("문서 상태", "document_status")
    ):
        return True
    if any(
        fields.get(key, "").strip().casefold() in {"1", "true", "yes", "예"}
        for key in ("테스트 문서", "filter_test")
    ):
        return True
    data = read_projection(fields)
    return not public_product_document(
        "", text, data.get("document_status") if data else None
    )


def _numbers(facts, definitions, *, contextual=None):
    out = {}
    for key, fact in facts.items():
        spec = definitions.get(key, {})
        param = spec.get("param")
        if (
            not param
            or not isinstance(fact, dict)
            or fact.get("state")
            or (fact.get("condition") and fact["condition"] != contextual)
        ):
            continue
        if spec.get("kind") == "dimensions":
            if fact.get("unit") != spec.get("unit"):
                continue
            axes = fact.get("axes", {})
            if not isinstance(axes, dict):
                continue
            for axis in spec["axes"]:
                if finite(axes.get(axis)):
                    out[param + "." + axis] = axes[axis]
        elif spec.get("kind") in {"quantity", "integer"}:
            if spec.get("unit") and fact.get("unit") != spec["unit"]:
                continue
            if finite(fact.get("value")):
                out[param] = fact["value"]
    return out


def typed_numbers(data):
    if not data:
        return {}, []
    spec = CONTRACT["categories"][data["category"]]
    common = _numbers(data["fields"], spec["fields"])
    configurations = []
    for row in data.get("configurations", []):
        if not isinstance(row, dict) or not isinstance(row.get("fields"), dict):
            continue
        configurations.append(
            {
                "name": row.get("name", ""),
                "condition": row.get("condition", ""),
                "num": {
                    **common,
                    **_numbers(
                        row["fields"],
                        spec["configurations"],
                        contextual=row.get("condition"),
                    ),
                },
            }
        )
    return common, configurations


def numeric_definitions(data):
    if not data:
        return {}
    definitions = CONTRACT["categories"][data["category"]]
    out = {}
    for section in ("fields", "configurations"):
        for spec in definitions[section].values():
            param = spec.get("param")
            if not param:
                continue
            if spec["kind"] == "dimensions":
                for axis in spec["axes"]:
                    out[param + "." + axis] = {
                        "unit": spec["unit"],
                        "label": (spec.get("label") or param.removeprefix("@"))
                        + " "
                        + axis,
                        "source_field": param,
                    }
            elif spec["kind"] in {"quantity", "integer"}:
                out[param] = {
                    "unit": spec.get("unit"),
                    "label": spec.get("label") or param.removeprefix("@"),
                }
    return out


def canonical_tags(field, text):
    """Field adapters leave the useful human-readable specification untouched."""
    if field in {"제조사", "칩셋제조사", "칩셋 제조사"}:
        aliases = {
            "intel": "Intel",
            "인텔": "Intel",
            "amd": "AMD",
            "에이엠디": "AMD",
            "nvidia": "NVIDIA",
            "엔비디아": "NVIDIA",
            "asus": "ASUS",
            "에이수스": "ASUS",
            "아수스": "ASUS",
            "msi": "MSI",
            "삼성": "Samsung",
            "삼성전자": "Samsung",
            "samsung": "Samsung",
            "gigabyte": "GIGABYTE",
            "기가바이트": "GIGABYTE",
        }
        return [aliases.get(text.strip().casefold(), text.strip())]
    if field in {
        "메모리 호환",
        "규격",
        "메모리 규격",
        "메모리 타입",
        "메모리 종류",
        "DDR 버전",
    }:
        generations = re.findall(
            r"(?<![\w])(?:LP)?DDR[2-6]X?(?![A-Za-z0-9])", text, re.I
        )
        if generations:
            return sorted({value.upper() for value in generations})
    return None


def parse_price(raw, *, price_kind="unspecified"):
    """No FX; preserve unknown amounts for display but never numeric comparison."""
    text = re.sub(r"<[^>]+>", "", raw or "").strip()
    match = re.fullmatch(
        r"(?:(USD|KRW|EUR|JPY|GBP|\$|₩|€|£)\s*)?([0-9]+(?:,[0-9]{3})*(?:\.\d+)?)\s*(USD|KRW|EUR|JPY|GBP|원|달러|엔|\$|₩|€|£)?(?:\s*\([^)]*\))?",
        text,
        re.I,
    )
    if not match:
        return None
    aliases = {
        "원": "KRW",
        "₩": "KRW",
        "$": "USD",
        "달러": "USD",
        "엔": "JPY",
        "€": "EUR",
        "£": "GBP",
    }
    left, amount, right = match.groups()
    currencies = [aliases.get(c, c.upper()) for c in (left, right) if c]
    if len(set(currencies)) > 1:
        return None
    amount = float(amount.replace(",", ""))
    return (
        {
            "amount": amount,
            "currency": currencies[0] if currencies else "UNKNOWN",
            "price_kind": price_kind,
        }
        if finite(amount)
        else None
    )


def price_fact(fields, field):
    data = read_projection(fields)
    definitions = CONTRACT["categories"][data["category"]]["fields"] if data else {}
    for key, spec in definitions.items():
        if spec.get("kind") == "price" and spec.get("param") == field:
            fact = data["fields"].get(key)
            if (
                not isinstance(fact, dict)
                or fact.get("state")
                or not finite(fact.get("amount"))
                or fact["amount"] < 0
            ):
                return None
            currency = str(fact.get("currency", "")).upper()
            return {
                "amount": fact["amount"],
                "currency": currency
                if re.fullmatch(r"[A-Z]{3}", currency)
                else "UNKNOWN",
                "price_kind": fact.get(
                    "price_kind", spec.get("price_kind", "unspecified")
                ),
            }
    return parse_price(
        fields.get(field, ""),
        price_kind="launch" if field == "출시가격" else "unspecified",
    )


def legacy_quantity(raw, unit=None):
    """Only an anchored scalar; slots and names never become millimetres."""
    text = re.sub(r"<[^>]+>", "", raw or "").strip()
    text = re.sub(r"^(?:전체|최대|길이|높이|두께|보드 전력|칩 TDP)\s+", "", text)
    match = re.fullmatch(
        r"(-?\d+(?:,\d{3})*(?:\.\d+)?)\s*([A-Za-z%가-힣/]+)?(?:\s*\([^)]*\))?", text
    )
    if not match:
        return None
    number, actual = match.groups()
    aliases = {"슬롯": "개", "slot": "개", "slots": "개"}
    if unit and aliases.get(actual, actual) != unit:
        return None
    n = float(number.replace(",", ""))
    return n if finite(n) else None


def legacy_dimensions(raw):
    """Only one complete, plainly labelled dimension set; never merge rows."""
    text = re.sub(r"<[^>]+>", "", raw or "").strip()
    # The producer may append a slot width to the same GPU display field.
    # Keep that separate from millimetres, and reject every other trailing note.
    named_text = re.sub(r"\s*,\s*\d+(?:\.\d+)?\s*슬롯\s*$", "", text)
    matches = list(
        re.finditer(r"(길이|높이|두께)\s*(\d+(?:\.\d+)?)\s*(mm|cm)\b", named_text)
    )
    if matches:
        if (
            named_text[: matches[0].start()].strip()
            or named_text[matches[-1].end() :].strip()
        ):
            return {}
        labels = [match[1] for match in matches]
        if len(labels) != len(set(labels)):
            return {}
        for previous, current in zip(matches, matches[1:]):
            if not re.fullmatch(
                r"[ \t]*,?[ \t]*", named_text[previous.end() : current.start()]
            ):
                return {}
        out = {
            {"길이": "length", "높이": "height", "두께": "thickness"}[match[1]]: float(
                match[2]
            )
            * (10 if match[3] == "cm" else 1)
            for match in matches
        }
        return out if all(finite(value) for value in out.values()) else {}
    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)\s*(mm|cm)\s*\(\s*([WDH])\s*[x×*]\s*([WDH])\s*[x×*]\s*([WDH])\s*\)\s*",
        text,
        re.I,
    )
    if match and {axis.upper() for axis in match.groups()[4:]} == {"W", "D", "H"}:
        *values, unit, a, b, c = match.groups()
        out = {
            axis.upper(): float(value) * (10 if unit.lower() == "cm" else 1)
            for axis, value in zip((a, b, c), values)
        }
        return out if all(finite(value) for value in out.values()) else {}
    return {}


def public_product_document(title, wikitext="", status=None, *, namespace=0):
    if namespace != 0:
        return False
    prefix = str(title).replace("_", " ").split(":", 1)
    if len(prefix) == 2 and prefix[0].strip().casefold() in {
        name.casefold()
        for name in CONTRACT["document_policy"]["non_product_namespaces"]
    }:
        return False
    statuses = set(CONTRACT["document_policy"]["test_statuses"])
    if str(status or "").strip().casefold() in statuses:
        return False
    text = str(wikitext or "")
    if "<!-- sffwiki:filter-test -->" in text.casefold():
        return False
    import mwparserfromhell

    # Inspect the first product infobox, including an alias inside a wrapper.
    # Nested/body examples must not change the status of that infobox.
    templates = mwparserfromhell.parse(text).filter_templates(recursive=True)
    names = {spec["template"].casefold() for spec in CONTRACT["categories"].values()}
    boxes = [
        template
        for template in templates
        if str(template.name).strip().replace("_", " ").split(":")[-1].strip().casefold() in names
        or any(str(p.name).strip() in {"이름", "제품명"} for p in template.params)
    ]
    if not boxes:
        # An unknown redirect may expose only the reserved status parameters.
        boxes = [
            template
            for template in templates
            if any(
                str(p.name).strip().casefold()
                in {"문서 상태", "document_status", "테스트 문서", "filter_test"}
                for p in template.params
            )
        ]
    for template in boxes[:1]:
        for parameter in template.params:
            key = str(parameter.name).strip().casefold()
            value = str(parameter.value).strip().casefold()
            if key in {"문서 상태", "document_status"} and value in statuses:
                return False
            if key in {"테스트 문서", "filter_test"} and value in {
                "1",
                "true",
                "yes",
                "예",
            }:
                return False
    return True
