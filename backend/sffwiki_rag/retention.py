"""Preview or prune inactive managed index generations."""

import argparse
import fcntl
import json
import math
import os
import re
import shutil
import time
from pathlib import Path
from uuid import uuid4

from sffwiki_rag.backup import active_generation
from sffwiki_rag.generations import (
    GenerationStore,
    SourceUnavailable,
    lock_generation,
    validated_snapshot,
)

GENERATION = re.compile(r"[a-f0-9]{64}")
RETIRED = re.compile(r"\.retired-[a-f0-9]{64}-[a-f0-9]{32}")
DAY_SECONDS = 86_400


def prune(store, *, keep_recent=2, max_age_days=7, apply=False):
    """Keep the active snapshot and preserve recent inactive rollback candidates."""
    if keep_recent < 0 or not 0 < max_age_days * DAY_SECONDS < math.inf:
        raise ValueError(
            "retention needs a nonnegative count and a finite positive age"
        )
    directory = store.root / "generations"
    if directory.is_symlink():
        raise SourceUnavailable()
    with (store.root / "sync.lock").open("rb") as writer_lock:
        mode = fcntl.LOCK_EX if apply else fcntl.LOCK_SH
        fcntl.flock(writer_lock.fileno(), mode | fcntl.LOCK_NB)
        active = active_generation(store.control)
        # A corrupt active generation must never trigger deletion of fallbacks.
        with lock_generation(directory / active):
            validated_snapshot(directory / active, active)
        now = time.time()
        inactive = []
        retired = []
        ignored = []
        for item in sorted(directory.iterdir()):
            if item.name == active:
                continue
            if item.is_symlink() or not item.is_dir():
                ignored.append(item.name)
                continue
            if RETIRED.fullmatch(item.name):
                retired.append(item)
                continue
            if not GENERATION.fullmatch(item.name):
                ignored.append(item.name)
                continue
            try:
                with lock_generation(item) as lock:
                    metadata = json.load(lock)
                built = float(metadata["built_at"])
                if not 0 < built <= now + 60 or item.name != metadata["generation"]:
                    raise ValueError("inconsistent generation metadata")
            except (OSError, ValueError, KeyError, TypeError, SourceUnavailable):
                ignored.append(item.name)
                continue
            inactive.append((built, item))
        inactive.sort(reverse=True)
        keep = [
            item
            for built, item in inactive
            if now - built <= max_age_days * DAY_SECONDS
        ][:keep_recent]
        candidates = [item for _, item in inactive if item not in keep]
        removed = []
        pinned = []
        if apply:
            for item in retired:
                shutil.rmtree(item)
                store._fsync(directory)
            for item in candidates:
                try:
                    lock = lock_generation(item, fcntl.LOCK_EX)
                except BlockingIOError:
                    pinned.append(item.name)
                    continue
                with lock:
                    quarantine = directory / f".retired-{item.name}-{uuid4().hex}"
                    os.rename(item, quarantine)
                    store._fsync(directory)
                    shutil.rmtree(quarantine)
                    store._fsync(directory)
                removed.append(item.name)
        return {
            "applied": apply,
            "active": active,
            "kept": [item.name for item in keep],
            "candidates": [item.name for item in candidates],
            "pinned": pinned,
            "removed": removed,
            "retired_leftovers": len(retired),
            "ignored": ignored,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--keep-recent", type=int, default=2)
    parser.add_argument("--max-age-days", type=float, default=7)
    parser.add_argument(
        "--apply", action="store_true", help="Remove eligible inactive generations"
    )
    args = parser.parse_args()
    report = prune(
        GenerationStore(args.root),
        keep_recent=args.keep_recent,
        max_age_days=args.max_age_days,
        apply=args.apply,
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
