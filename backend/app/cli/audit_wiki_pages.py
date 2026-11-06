"""Audit existing wiki pages. Read-only: it never writes to the wiki or a database.

python -m app.cli.audit_wiki_pages --category psu --output psu.json --markdown psu.md
python -m app.cli.audit_wiki_pages --output new.json --compare-to old.json
"""

import argparse
import json
import sys
from pathlib import Path

from app.audit import report as reports
from app.audit.run import audit


def _write(path, text, overwrite):
    target = Path(path)
    if target.exists() and not overwrite:
        raise SystemExit(f"{target} already exists; pass --overwrite")
    target.write_text(text, encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--category", default="", help="schema category such as psu")
    parser.add_argument("--title", action="append", default=[], help="repeatable exact title")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--check-sources", action="store_true", help="fetch every source URL")
    parser.add_argument("--compare-to", help="previous JSON report")
    parser.add_argument("--output", help="JSON report path")
    parser.add_argument("--markdown", help="Markdown report path")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    pages, issues = audit(
        args.title,
        category=args.category,
        offset=args.offset,
        limit=args.limit,
        check_sources=args.check_sources,
    )
    result = reports.build(
        pages,
        issues,
        scope={
            "category": args.category,
            "titles": args.title,
            "offset": args.offset,
            "limit": args.limit,
            "check_sources": args.check_sources,
        },
    )
    if args.compare_to:
        previous = json.loads(Path(args.compare_to).read_text(encoding="utf-8"))
        result["diff"] = reports.compare(result, previous)
    if args.output:
        _write(args.output, json.dumps(result, ensure_ascii=False, indent=2), args.overwrite)
    if args.markdown:
        _write(args.markdown, reports.to_markdown(result), args.overwrite)
    json.dump(
        {k: result[k] for k in ("run_id", "findings_hash", "summary")},
        sys.stdout,
        ensure_ascii=False,
        indent=2,
    )
    print()


if __name__ == "__main__":
    main()
