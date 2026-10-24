"""Fail CI if independently bundled producer/consumer contracts diverge."""

import ast
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / "shared/product_projection.json").read_bytes()
for relative in (
    "backend/app/products/product_projection.json",
    "filter-extension/backend/product_projection.json",
):
    assert (
        root / relative
    ).read_bytes() == source, f"Projection contract differs: {relative}"


def policy_ast(relative):
    tree = ast.parse((root / relative).read_text())
    policy = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "public_product_document"
    )
    return ast.dump(policy, include_attributes=False)


policy = policy_ast("shared/product_policy.py")
for relative in (
    "backend/app/products/projection.py",
    "filter-extension/backend/projection.py",
):
    assert policy_ast(relative) == policy, f"Public document policy differs: {relative}"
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
print("Product projection contracts, schema shapes and public document policies match")
