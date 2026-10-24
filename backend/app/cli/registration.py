"""Explicit, audited dry-run promotion; execution always revalidates current evidence."""

import argparse
import json

from app.core.config import settings
from app.registration.state import ApprovalState


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["promote-dry-run"])
    parser.add_argument("post_no", type=int, nargs="+")
    parser.add_argument("--operator", required=True)
    parser.add_argument("--reason", required=True)
    args = parser.parse_args()
    state = ApprovalState(settings.AUTO_APPROVAL_DB_PATH)
    result = [
        {
            "post_no": post,
            "promoted": state.promote_dry_run(post, operator=args.operator, reason=args.reason),
        }
        for post in args.post_no
    ]
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
