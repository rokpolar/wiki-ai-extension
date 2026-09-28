#!/usr/bin/env python3
"""Manual live diagnostic for a DC gallog registration candidate."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from app.registration.dc_client import DcRegistrationClient


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("uid", nargs="?", default="mjatalmo")
    parser.add_argument("--gallery", default="SFF")
    parser.add_argument("--threshold", type=int, default=100)
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    result = DcRegistrationClient().count_gallery_activity(
        args.uid,
        args.gallery,
        threshold=args.threshold,
        use_cache=not args.no_cache,
    )
    payload = asdict(result)
    payload["status"] = (
        "private" if result.private else ("eligible" if result.threshold_reached else "ineligible")
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
