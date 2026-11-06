"""Compare Work items and drafts with the wiki. `report` writes nothing.

python -m app.cli.work_reconcile report
python -m app.cli.work_reconcile apply --operator NAME --reason TEXT [--item ITEM_ID]
"""

import argparse
import json

from app.collection import reconcile


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("report")
    retire = commands.add_parser("apply", help="retire items classified published_elsewhere")
    retire.add_argument("--operator", required=True)
    retire.add_argument("--reason", required=True)
    retire.add_argument("--item", action="append", default=[])
    args = parser.parse_args(argv)
    if args.command == "apply":
        result = reconcile.apply(
            operator=args.operator, reason=args.reason, item_ids=set(args.item)
        )
    else:
        result = reconcile.report()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
