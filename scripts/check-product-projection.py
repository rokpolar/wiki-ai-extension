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


def policy_ast(relative):
    tree = ast.parse((root / relative).read_text())
    policy = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "public_product_document"
    )
    return ast.dump(policy, include_attributes=False)


policy = policy_ast("shared/product_policy.py")
for relative in ("backend/app/products/projection.py",):
    assert policy_ast(relative) == policy, f"Public document policy differs: {relative}"
# schema.py is the single definition; the bundled JSON must say exactly what it derives.
# `--write` regenerates both copies. That is a contract change: the consumer pins the
# file's sha256, so regenerate filter-contract-examples.json and update the consumer too.
sys.path.insert(0, str(root / "backend"))
from app.products.projection import contract_categories  # noqa: E402

contract = json.loads(source)
if "--write" in sys.argv[1:]:
    text = json.dumps(
        {**contract, "categories": contract_categories()}, ensure_ascii=False, indent=2
    )
    for relative in (
        "shared/product_projection.json",
        "backend/app/products/product_projection.json",
    ):
        (root / relative).write_text(text + "\n")
    sys.exit("Wrote both projection copies; regenerate the contract examples next.")
assert (
    contract["categories"] == contract_categories()
), "product_projection.json differs from schema.py; run with --write after an intended change"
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
