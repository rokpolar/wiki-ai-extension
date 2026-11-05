"""Import explicit Work products or recover blocked items with a durable audit history."""

import argparse
import json
from pathlib import Path

from app.collection.queue import QueueError, recovery_history, requeue_blocked
from app.collection.work import import_products


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    history = commands.add_parser("history")
    history.add_argument("item_id")
    importing = commands.add_parser(
        "import-products", help="Work 제품 목록 JSON 등록 (기본 미리보기)"
    )
    importing.add_argument("--file", type=Path, required=True)
    importing.add_argument("--owner", required=True, help="MCP에 연결할 실제 위키 사용자명")
    importing.add_argument("--apply", action="store_true", help="확인한 목록을 서버 큐에 등록")
    requeue = commands.add_parser("requeue")
    requeue.add_argument("item_id")
    requeue.add_argument("--operator", required=True)
    requeue.add_argument("--reason", required=True)
    requeue.add_argument(
        "--state", choices=["discovered", "unresolved", "eligible"], default="discovered"
    )
    args = parser.parse_args()
    try:
        if args.action == "import-products":
            from app.plugin.tools import WorkProduct

            payload = json.loads(args.file.read_text())
            rows = payload["products"] if isinstance(payload, dict) else payload
            if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
                raise QueueError("1~500개의 products 목록이 필요합니다.")
            products = [WorkProduct.model_validate(row).model_dump() for row in rows]
            result = (
                import_products(args.owner, products)
                if args.apply
                else {
                    "apply": False,
                    "owner": args.owner,
                    "count": len(products),
                    "products": products,
                }
            )
        elif args.action == "history":
            result = recovery_history(args.item_id)
        else:
            result = requeue_blocked(
                args.item_id, operator=args.operator, reason=args.reason, to_state=args.state
            )
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
