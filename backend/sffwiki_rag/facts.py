"""Build field-level facts from retrieved, versioned product data."""

import json
import re


def field_facts(db, rows):
    facts = {}

    def add(row, field, value, unit="", condition=""):
        if type(value) not in (int, float, str):
            return
        key = f"{row['id']}:{field}"
        facts[key] = {
            "id": key,
            "evidence_id": row["id"],
            "product": row["title"],
            "field": field,
            "value": value,
            "unit": unit,
            "condition": condition,
        }

    for row in rows:
        loc = row["locator"]
        if loc == "infobox":
            record = db.execute(
                "SELECT facts FROM catalog WHERE revision=?", (row["revision"],)
            ).fetchone()
            if not record:
                continue
            data = json.loads(record["facts"])
            for field, item in data.get("fields", {}).items():
                add(row, field, item.get("value"), item.get("unit", ""))
            for i, config in enumerate(data.get("configurations", [])):
                condition = config.get("name", "") + " / " + config.get("condition", "")
                for field, item in config.items():
                    if isinstance(item, dict):
                        add(
                            row,
                            f"configurations.{i}.{field}",
                            item.get("value"),
                            item.get("unit", ""),
                            condition,
                        )
        if loc.startswith("sku/"):
            sku = json.loads(row["body"])
            condition = json.dumps(sku, ensure_ascii=False)
            units = {"capacity_gb": "GB", "write_mbs": "MB/s", "read_mbs": "MB/s"}
            for field, value in sku.items():
                if field in units:
                    add(row, field, value, units[field], condition)
            option = sku.get("option", "")
            package = re.fullmatch(r"([1-9][0-9]*)\s*(?:팩|pack)", option.strip(), re.I)
            if option.strip() == "단품":
                add(row, "package_count", 1, "개", condition)
            elif package:
                add(row, "package_count", int(package[1]), "개", condition)
            kit = re.search(r"(\d+)\s*[×x]\s*(\d+)\s*GB", option)
            if kit:
                add(row, "module_count", int(kit[1]), "개", condition)
                add(row, "module_capacity", int(kit[2]), "GB", condition)
        if loc.startswith("section/"):
            for i, match in enumerate(
                re.finditer(
                    r"(\d+(?:\.\d+)?)\s*[×xX]\s*(\d+(?:\.\d+)?)\s*[×xX]\s*(\d+(?:\.\d+)?)\s*mm",
                    row["body"],
                )
            ):
                # Only fan geometry has a stable W×H×thickness interpretation here.
                category = db.execute(
                    "SELECT category FROM catalog WHERE revision=?", (row["revision"],)
                ).fetchone()
                if category and category["category"] == "fan":
                    for field, value in zip(
                        ("width", "height", "thickness"), match.groups(), strict=False
                    ):
                        add(row, f"dimensions.{i}.{field}", float(value), "mm", match[0])
    return facts


def validate_claims(claims, facts, evidence_ids):
    if not isinstance(claims, list):
        return False
    for claim in claims:
        if not isinstance(claim, dict):
            return False
        fact = facts.get(claim.get("fact_id"))
        if not fact or fact["evidence_id"] not in evidence_ids:
            return False
        if type(claim.get("value")) not in (int, float, str):
            return False
        unit = claim.get("unit")
        count_alias = (
            fact.get("field") == "module_count"
            and fact["unit"] == "개"
            and unit in ("개", "장", "個")
        )
        if claim["value"] != fact["value"] or (unit != fact["unit"] and not count_alias):
            return False
    return True
