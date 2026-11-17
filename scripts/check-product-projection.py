"""Fail CI if independently bundled producer/consumer contracts diverge."""

import ast
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / "shared/product_projection.json").read_bytes()
for relative in ("backend/app/products/product_projection.json",):
    assert (root / relative).read_bytes() == source, f"Projection contract differs: {relative}"


def policy_ast(relative, name):
    tree = ast.parse((root / relative).read_text())
    policy = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name
    )
    return ast.dump(policy, include_attributes=False)


# The application keeps the review rule with its other title rules.
for name, relative in (
    ("public_product_document", "backend/app/products/projection.py"),
    ("is_review_title", "backend/app/core/titles.py"),
):
    policy = policy_ast("shared/product_policy.py", name)
    assert policy_ast(relative, name) == policy, f"{name} differs: {relative}"
# The producer schema may add validation details, but comparable fact shapes
# must remain aligned with the neutral consumer contract.
sys.path.insert(0, str(root / "backend"))
from app.products.schema import CATEGORIES  # noqa: E402

contract = json.loads(source)
assert set(CATEGORIES) == set(contract["categories"])
for category, schema in CATEGORIES.items():
    for section in ("fields", "configurations"):
        definitions = contract["categories"][category][section]
        assert set(schema.get(section, {})) == set(definitions), (category, section)
        for field, spec in schema.get(section, {}).items():
            projected = definitions[field]
            for shape in ("kind", "unit"):
                assert spec.get(shape) == projected.get(shape), (
                    category,
                    section,
                    field,
                    shape,
                )
            assert list(spec.get("axes", [])) == projected.get("axes", []), (
                category,
                section,
                field,
            )
# The independent consumer pins these observed outputs. Check the producer here
# so its CI cannot silently invalidate that compatibility evidence.
from app.products.record import normalize_record  # noqa: E402

examples = json.loads((root / "shared/filter-contract-examples.json").read_text())
assert hashlib.sha256(source).hexdigest() == examples["projection_contract_sha256"]
for case in examples["record_cases"]:
    result = normalize_record(deepcopy(case["record"]))
    assert result["ok"], result["errors"]
    assert result["infobox_fields"] == case["expected_infobox_fields"]

from app.products.projection import public_product_document  # noqa: E402

for case in examples["policy_cases"]:
    assert public_product_document(**case["arguments"]) == case["expected"]
print("Product projection contracts, schema shapes and public document policies match")
