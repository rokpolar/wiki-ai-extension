"""Export owner-scoped product research as linked JSONL or Excel data tables."""

import argparse
import json
from pathlib import Path

from app.collection.dataset import export_jsonl, export_xlsx, status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--format", choices=("jsonl", "xlsx"), default="jsonl")
    parser.add_argument("--product-id", action="append", dest="products")
    parser.add_argument(
        "--history", action="store_true", help="Include immutable older submissions"
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.output is None:
        print(json.dumps(status(args.owner), ensure_ascii=False))
        return
    if args.output.exists() and not args.overwrite:
        parser.error("output already exists; choose another path or use --overwrite")
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        exporter = export_xlsx if args.format == "xlsx" else export_jsonl
        counts = exporter(
            args.owner, args.output, product_ids=args.products, latest_only=not args.history
        )
    except (ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps({"path": str(args.output.resolve()), "counts": counts}, ensure_ascii=False))


if __name__ == "__main__":
    main()
