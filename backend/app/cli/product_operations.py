"""Local operator queries removed from the general MCP tool inventory.

Run from backend: python -m app.cli.product_operations --help
Input files are JSON. These commands never publish or upload.
"""

import argparse
import json
from pathlib import Path

from app.core.principal import DraftPrincipal
from app.drafts.status import status
from app.products.migration import dry_run
from app.products.record import normalize_record


def get_product_history(principal, *, product_id="", wiki_title=""):
    """Read stored history; it does not prove the current wiki text is unchanged."""
    return status(
        principal.username, product_id=product_id, wiki_title=wiki_title, principal=principal
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    normalize = commands.add_parser("normalize-record", help="Validate a saved Product Record")
    normalize.add_argument("input", type=Path)
    migration = commands.add_parser("inspect-infobox", help="Classify a saved page snapshot")
    migration.add_argument("input", type=Path, help="JSON: page_title, wikitext, revision_id")
    history = commands.add_parser("product-history", help="Read local product history")
    history.add_argument("--owner", required=True)
    history.add_argument("--account-id", required=True)
    history.add_argument("--wiki-id", required=True)
    history.add_argument("--user-id", required=True, type=int)
    target = history.add_mutually_exclusive_group(required=True)
    target.add_argument("--product-id", default="")
    target.add_argument("--wiki-title", default="")
    args = parser.parse_args(argv)
    if args.command == "product-history":
        principal = DraftPrincipal(args.owner, args.wiki_id, args.user_id, args.account_id)
        result = get_product_history(
            principal, product_id=args.product_id, wiki_title=args.wiki_title
        )
    else:
        data = json.loads(args.input.read_text())
        # A record with revisions generates one infobox per revision, held to their rules.
        strict = isinstance(data, dict) and bool(data.get("revisions"))
        result = (
            normalize_record(data, revision_infoboxes=strict)
            if args.command == "normalize-record"
            else dry_run(data["page_title"], data["wikitext"], data.get("revision_id"))
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
