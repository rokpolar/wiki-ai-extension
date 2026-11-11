"""Rewrite the MCP tool contract snapshots from the registered tools.

    python scripts/regenerate-mcp-contracts.py          # write both snapshots
    python scripts/regenerate-mcp-contracts.py --check  # exit 1 and list differences

Run it from the repository root with the backend virtual environment. Only regenerate after
an intended contract change; ChatGPT needs a metadata refresh once such a change is deployed.
"""

import argparse
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from tests import contract_snapshots  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report differences, write nothing")
    args = parser.parse_args()
    changed = False
    for filename in contract_snapshots.SNAPSHOTS:
        old = contract_snapshots.stored(filename)
        new = contract_snapshots.compute(filename)
        added = sorted(set(new) - set(old))
        removed = sorted(set(old) - set(new))
        modified = sorted(name for name in set(old) & set(new) if old[name] != new[name])
        for label, names in (
            ("added", added),
            ("removed", removed),
            ("changed", modified),
        ):
            if names:
                changed = True
                print(f"{filename}: {label}: {', '.join(names)}")
        if not args.check:
            contract_snapshots.write(filename, new)
    if args.check:
        return 1 if changed else 0
    print("snapshots written" if changed else "snapshots already current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
