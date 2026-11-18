"""Fail CI if independently bundled producer/consumer contracts diverge."""

import ast
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

root = Path(__file__).resolve().parents[1]
COPIES = ("shared/product_projection.json", "backend/app/products/product_projection.json")
# schema.py is the single definition; the bundled JSON must say exactly what it derives.
# `--write` rewrites both copies only when the derived content changed, so a no-op keeps the
# bytes the consumer pins by sha256. After a real change, regenerate
# filter-contract-examples.json and update the consumer's copy too.
sys.path.insert(0, str(root / "backend"))
from app.products.schema import contract_categories  # noqa: E402

if "--write" in sys.argv[1:]:
    data = (root / COPIES[0]).read_bytes()
    current = json.loads(data)
    if current["categories"] == contract_categories():
        print("Projection categories already match schema.py")
    else:
        derived = {**current, "categories": contract_categories()}
        data = (json.dumps(derived, ensure_ascii=False, indent=2) + "\n").encode()
        print("Projection changed: regenerate filter-contract-examples.json and the consumer copy")
    for relative in COPIES:
        if (root / relative).read_bytes() != data:
            (root / relative).write_bytes(data)
    sys.exit(0)

source = (root / COPIES[0]).read_bytes()
for relative in COPIES[1:]:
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
contract = json.loads(source)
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
