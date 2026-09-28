"""디시 갤로그 활동량 확인 — 자동 승인 기준을 사람이 직접 점검할 때 쓴다.

python -m app.cli.approval_check <data-uid> [--gallery SFF] [--threshold 100] [--no-cache]
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from app.registration.dc_client import RegistrationDcClient


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("uid", help="디시 고정닉 data-uid")
    parser.add_argument("--gallery", default="SFF")
    parser.add_argument("--threshold", type=int, default=100)
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    result = RegistrationDcClient().count_gallery_activity(
        args.uid, args.gallery, threshold=args.threshold, use_cache=not args.no_cache
    )
    status = (
        "private" if result.private else ("eligible" if result.threshold_reached else "ineligible")
    )
    print(json.dumps({**asdict(result), "status": status}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
