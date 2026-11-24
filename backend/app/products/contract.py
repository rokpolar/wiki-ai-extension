"""JSON Schema and runtime validation generated from the same category definitions."""

from copy import deepcopy
from datetime import datetime
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker

from app.products.schema import CATEGORIES, SOURCE_KINDS

TEXT = {"type": "string", "minLength": 1}
NUMBER = {
    "anyOf": [
        {"type": "number"},
        {"type": "string", "pattern": r"^-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$"},
    ]
}
IDS = {"type": "array", "items": TEXT, "uniqueItems": True}
DERIVATION = {
    "type": "object",
    "required": ["operation", "inputs"],
    "properties": {
        "operation": {"enum": ["sum", "box_volume", "unit_conversion"]},
        "inputs": {"type": "array", "minItems": 1, "items": {"type": "string", "pattern": "^/"}},
    },
    "additionalProperties": False,
}
COMMON = {
    "source_ids": IDS,
    "condition": {"type": "string"},
    "tolerance": {"type": "string"},
    "value_origin": {"enum": ["manufacturer_stated", "calculated", "measured"]},
    "derivation": DERIVATION,
}
SOURCE = {
    "type": "object",
    "required": ["source_id", "checked_at", "locator", "applies_to", "kind"],
    "allOf": [
        {
            "if": {"properties": {"kind": {"const": "user_provided"}}, "required": ["kind"]},
            "then": {"required": ["evidence"], "properties": {"evidence": TEXT}},
            "else": {"required": ["url"]},
        }
    ],
    "properties": {
        "source_id": TEXT,
        "url": TEXT,
        "checked_at": TEXT,
        "locator": TEXT,
        "kind": {"enum": list(SOURCE_KINDS)},
        "read_method": {"enum": ["mcp", "browser", "other"]},
        "read_status": {"enum": ["observed", "client_reported", "failed"]},
        "alternate_read": {
            "type": "object",
            "required": ["method", "tool", "evidence"],
            "properties": {
                "method": {"enum": ["mcp", "browser"]},
                "tool": TEXT,
                "evidence": TEXT,
            },
            "additionalProperties": False,
        },
        "applies_to": {
            "type": "object",
            "required": ["model"],
            "properties": {
                "model": TEXT,
                "hardware_revision": {"type": ["string", "null"]},
                "variant": {"type": ["string", "null"]},
            },
        },
    },
    "additionalProperties": True,
}


def fact_schema(spec, require_sources=True):
    kind = spec["kind"]
    props = deepcopy(COMMON)
    required = ["value"]
    if kind in {"quantity", "integer"}:
        props["value"] = deepcopy(NUMBER) if kind == "quantity" else {"type": "integer"}
        if spec.get("unit"):
            props["unit"] = {"const": spec["unit"]}
    elif kind == "dimensions":
        required = ["axes"]
        props.update(
            axes={
                "type": "object",
                "required": list(spec["axes"]),
                "properties": {axis: deepcopy(NUMBER) for axis in spec["axes"]},
                "additionalProperties": False,
            },
            unit={"const": spec["unit"]},
        )
    elif kind == "list":
        required = ["items"]
        props["items"] = {
            "type": "array",
            "items": (
                {"anyOf": [TEXT, fact_schema(spec["item"], require_sources=False)]}
                if spec["item"]["kind"] == "text"
                else fact_schema(spec["item"], require_sources=False)
            ),
        }
    elif kind == "number_set":
        required = ["items"]
        props["unit"] = {"const": spec["unit"]}
        props["items"] = {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": {
                "type": "integer" if spec.get("integer") else "number",
                "exclusiveMinimum": 0,
            },
        }
    elif kind == "enum":
        props["value"] = {"enum": list(spec["choices"])}
    elif kind == "bool":
        props["value"] = {"type": "boolean"}
    elif kind in {"text", "date"}:
        props["value"] = {"type": "string"}
    elif kind == "price":
        required = ["amount", "currency", "region", "as_of"]
        props.update(
            amount=deepcopy(NUMBER),
            currency=TEXT,
            region=TEXT,
            as_of=TEXT,
            price_kind={"enum": ["launch", "retail", "street", "msrp", "unspecified"]},
        )
    elif kind == "warranty":
        required = ["years"]
        props.update(years=deepcopy(NUMBER), region={"type": ["string", "null"]})
    elif kind == "mount":
        required = ["position", "size", "count"]
        props.update(
            position=TEXT,
            size=deepcopy(NUMBER),
            count={"type": "integer", "minimum": 1},
            max_thickness=deepcopy(NUMBER),
            unit={"const": "mm"},
        )
    else:
        raise ValueError(f"Unknown kind: {kind}")
    if kind == "date":
        props["value"]["pattern"] = r"^\d{4}(?:-\d{2})?(?:-\d{2})?$"
    if spec.get("major") and require_sources:
        required.append("source_ids")
        props["source_ids"] = {**deepcopy(IDS), "minItems": 1}
    state = {
        "type": "object",
        "required": ["state"],
        "properties": {**deepcopy(COMMON), "state": {"enum": ["unknown", "not_applicable"]}},
        "additionalProperties": False,
    }
    return {
        "anyOf": [
            {"type": "null"},
            state,
            {
                "type": "object",
                "required": required,
                "properties": props,
                "additionalProperties": False,
            },
        ]
    }


# What one SSD SKU (one capacity, with or without a heatsink) states beside its SKU code.
SSD_SKU_PROPERTIES = {
    "capacity_gb": {"type": "number", "exclusiveMinimum": 0},
    "read_mbs": {"type": "number", "exclusiveMinimum": 0},
    "write_mbs": {"type": "number", "exclusiveMinimum": 0},
    "endurance_tbw": {"type": "number", "exclusiveMinimum": 0},
    "heatsink": {"type": "boolean"},
    # Flat, so the SKU JSON row never nests objects (a nested close would read as "}}").
    "price_amount": {"type": "number", "exclusiveMinimum": 0},
    "price_currency": {**TEXT, "pattern": r"^[A-Z]{3}$"},
    "price_region": TEXT,
    "price_as_of": TEXT,
}


def record_schema(category):
    spec = CATEGORIES[category]
    fields = {
        "type": "object",
        "properties": {k: fact_schema(v) for k, v in spec["fields"].items()},
        "additionalProperties": True,
    }
    config = {
        "name": TEXT,
        "condition": {"type": "string"},
        **{key: fact_schema(value) for key, value in spec.get("configurations", {}).items()},
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["product_id", "category", "manufacturer", "model"],
        "properties": {
            "product_id": TEXT,
            "category": {"const": category},
            "manufacturer": TEXT,
            "model": TEXT,
            **{
                k: {"type": ["string", "null"]}
                for k in ("variant", "hardware_revision", "model_number")
            },
            "aliases": {"type": "array", "items": TEXT},
            "notes": {"type": ["string", "array", "null"]},
            "schema_version": TEXT,
            "document_status": {"enum": ["production", "test"]},
            "fields": fields,
            "configurations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["name"],
                    "properties": config,
                    "additionalProperties": True,
                },
            },
            "sources": {"type": "array", "items": SOURCE},
            "skus": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["sku", "source_ids"],
                    "properties": {
                        "sku": TEXT,
                        "color": TEXT,
                        "option": TEXT,
                        "variant": {"type": ["string", "null"]},
                        "hardware_revision": {"type": ["string", "null"]},
                        "source_ids": IDS,
                        **(
                            {
                                "capacity_gb": {"type": "number", "exclusiveMinimum": 0},
                                "speed_mts": {
                                    "type": "array",
                                    "minItems": 1,
                                    "uniqueItems": True,
                                    "items": {"type": "integer", "minimum": 1},
                                },
                                "timings": {**TEXT, "pattern": r"^[^/]+$"},
                                "voltage_v": {"type": "number", "exclusiveMinimum": 0},
                            }
                            if category == "ram"
                            else SSD_SKU_PROPERTIES
                            if category == "ssd"
                            else {}
                        ),
                    },
                    "additionalProperties": False,
                },
            },
            "revisions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": TEXT,
                        # A revision without one is named by its name, as older records were.
                        "hardware_revision": {"type": ["string", "null"]},
                        # Older one-infobox records may scope a revision by variant.
                        "variant": {"type": ["string", "null"]},
                        "fields": fields,
                        "configurations": {
                            "type": "array",
                            "items": {"type": "object", "required": ["name"], "properties": config},
                        },
                    },
                    "additionalProperties": False,
                },
            },
            "source_conflicts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["field", "source_ids", "details"],
                    "properties": {
                        "field": TEXT,
                        "source_ids": {**deepcopy(IDS), "minItems": 1},
                        "details": TEXT,
                        "severity": {"enum": ["core", "optional"]},
                        "alternatives": {"type": "array", "items": {"type": "object"}},
                    },
                    "additionalProperties": False,
                },
            },
        },
        "additionalProperties": True,
    }


def example_record(category):
    fields = {
        "case": {"volume": {"value": 9.95, "unit": "L"}},
        "cpu_cooler": {
            "heatsink_height": {"value": 38, "unit": "mm"},
            "fan_thickness": {"value": 15, "unit": "mm"},
        },
        "fan": {"size": {"value": 120, "unit": "mm"}},
        "motherboard": {"socket": {"value": "AM5"}},
        "modt": {"processor": {"value": "Example Mobile CPU"}},
        "gpu": {"length": {"value": 306.8, "unit": "mm"}},
        "psu": {"rated_output": {"value": 750, "unit": "W"}},
        "cpu": {"cores": {"value": 8}, "threads": {"value": 16}},
        "ram": {"capacity": {"value": 32, "unit": "GB"}},
        "ssd": {"capacity": {"value": 2000, "unit": "GB"}},
        "hdd": {
            "capacity": {"value": 20000, "unit": "GB"},
            "rotation_speed": {"value": 7200, "unit": "RPM"},
        },
        "accessory": {"accessory_type": {"value": "PCIe 라이저 케이블"}},
        "laptop": {"processor": {"value": "Example CPU"}, "graphics": {"value": "Example GPU"}},
        "minipc": {"processor": {"value": "Example CPU"}, "graphics": {"value": "Example iGPU"}},
        "monitor": {"panel": {"value": "IPS"}, "resolution": {"value": "2560 × 1440 px"}},
        "tablet_pc": {
            "processor": {"value": "Example SoC"},
            "battery": {"value": "8000 mAh"},
            "os": {"value": "Example OS"},
        },
    }[category]
    for value in fields.values():
        value["source_ids"] = ["s1"]
    if category == "case":
        fields["volume_method"] = {"value": "manufacturer_stated"}
    return {
        "product_id": f"{category}:example:model",
        "category": category,
        "manufacturer": "Example",
        "model": "Example Model",
        "variant": None,
        "hardware_revision": None,
        "model_number": None,
        "aliases": [],
        "fields": fields,
        "configurations": [],
        "revisions": [],
        "source_conflicts": [],
        "skus": [],
        "sources": [
            {
                "source_id": "s1",
                "url": "https://example.com/product",
                "checked_at": "2026-10-12",
                "locator": "Specifications",
                "applies_to": {"model": "Example Model", "hardware_revision": None},
                "kind": "official",
            }
        ],
    }


def ssd_family_example() -> dict:
    """An SSD sold in several capacities: one SKU per capacity, each with its own specs."""
    record = example_record("ssd")
    record["fields"].pop("capacity", None)
    record["skus"] = [
        {
            "sku": sku,
            "capacity_gb": gb,
            "read_mbs": read,
            "write_mbs": write,
            "endurance_tbw": tbw,
            "heatsink": False,
            "price_amount": price,
            "price_currency": "USD",
            "price_region": "US",
            "price_as_of": "2024-01",
            "source_ids": ["s1"],
        }
        for sku, gb, read, write, tbw, price in (
            ("EX-1TB", 1000, 7000, 6000, 600, 99.99),
            ("EX-2TB", 2000, 7400, 6800, 1200, 179.99),
        )
    ]
    return record


def ram_family_example():
    record = example_record("ram")
    record["fields"] = {
        "capacity_gb": {"items": [16, 32], "source_ids": ["s1"]},
        "speed_mts": {"items": [4800, 5600, 6000], "source_ids": ["s1"]},
    }
    record["skus"] = [
        {
            "sku": "EX-16-6000",
            "capacity_gb": 16,
            "speed_mts": [4800, 6000],
            "timings": "CL30",
            "source_ids": ["s1"],
        },
        {
            "sku": "EX-32-5600",
            "capacity_gb": 32,
            "speed_mts": [4800, 5600],
            "timings": "CL36",
            "source_ids": ["s1"],
        },
    ]
    return record


def shape_errors(record, category):
    result = []

    def relevant(error):
        if error.validator == "anyOf" and error.context:
            choices = error.schema["anyOf"]
            target = (
                1
                if isinstance(error.instance, dict) and "state" in error.instance
                else len(choices) - 1
            )
            if len(choices) == 2 and isinstance(error.instance, (int, float)):
                target = 0
            selected = [e for e in error.context if e.schema_path and e.schema_path[0] == target]
            for child in selected or error.context:
                yield from relevant(child)
        else:
            yield error

    raw = Draft202012Validator(record_schema(category), format_checker=FormatChecker()).iter_errors(
        record
    )
    for error in (leaf for parent in raw for leaf in relevant(parent)):
        path = "$" + "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in error.absolute_path
        )
        missing = None
        if error.validator == "required":
            import re

            match = re.match(r"'([^']+)' is a required property", error.message)
            if match:
                missing = match[1]
                path += "." + missing
        result.append(
            {
                "code": "missing_source" if missing == "source_ids" else "bad_value",
                "path": path,
                "expected": error.schema,
                "actual": error.instance,
                "message": error.message,
                "field": path[2:],
            }
        )
    return result


def source_errors(source, path):
    result = []
    try:
        parsed = urlsplit(source.get("url", ""))
        valid = (source.get("kind") == "user_provided" and not source.get("url")) or (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and not parsed.username
            and not parsed.password
        )
    except ValueError:
        valid = False
    if not valid:
        result.append(
            {
                "code": "bad_source",
                "path": path + ".url",
                "expected": "HTTP(S) URL without credentials",
                "message": "출처 URL 형식 오류",
            }
        )
    try:
        datetime.fromisoformat(source["checked_at"].replace("Z", "+00:00"))
    except ValueError:
        result.append(
            {
                "code": "bad_source",
                "path": path + ".checked_at",
                "expected": "ISO date or datetime",
                "message": "출처 조회 날짜 형식 오류",
            }
        )
    return result
