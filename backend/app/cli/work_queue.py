"""Local operator recovery of blocked Work items, with a durable audit history."""

import argparse
import json

from app.collection.queue import QueueError, recovery_history, requeue_blocked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    history = commands.add_parser("history")
    history.add_argument("item_id")
    requeue = commands.add_parser("requeue")
    requeue.add_argument("item_id")
    requeue.add_argument("--operator", required=True)
    requeue.add_argument("--reason", required=True)
    requeue.add_argument(
        "--state", choices=["discovered", "unresolved", "eligible"], default="discovered"
    )
    args = parser.parse_args()
    try:
        result = (
            recovery_history(args.item_id)
            if args.action == "history"
            else requeue_blocked(
                args.item_id, operator=args.operator, reason=args.reason, to_state=args.state
            )
        )
    except QueueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
