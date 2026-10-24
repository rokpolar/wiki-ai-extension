"""Rebuild one owner's derived photo queue from immutable outcomes (no wiki writes)."""

import argparse
import json

from app.collection.dataset import repair_photo_backfill


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist the projection; default previews and rolls back",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            {"applied": args.apply, **repair_photo_backfill(args.owner, dry_run=not args.apply)}
        )
    )


if __name__ == "__main__":
    main()
