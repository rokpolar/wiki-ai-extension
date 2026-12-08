"""Download an explicitly listed public revision set; resume from validated batches."""

import argparse
import json
import time
from pathlib import Path

import requests

from sffwiki_rag.index import API


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    ids = json.loads(args.manifest.read_text())
    cache = args.output.parent / "revision_batches"
    cache.mkdir(exist_ok=True, parents=True)
    pages = []
    for start in range(0, len(ids), 40):
        group = ids[start : start + 40]
        file = cache / f"{group[0]}-{group[-1]}.json"
        if file.exists():
            batch = json.loads(file.read_text())
        else:
            response = requests.get(
                API,
                params={
                    "action": "query",
                    "prop": "revisions",
                    "revids": "|".join(map(str, group)),
                    "rvprop": "ids|content",
                    "rvslots": "main",
                    "format": "json",
                    "formatversion": 2,
                    "maxlag": 5,
                },
                timeout=30,
            )
            response.raise_for_status()
            batch = response.json()["query"]["pages"]
            time.sleep(0.1)
        actual = {
            r["revid"]
            for p in batch
            for r in p.get("revisions", [])
            if "content" in r["slots"]["main"]
        }
        if set(group) != actual:
            raise ValueError(f"불완전한 배치 {group[0]}-{group[-1]}")
        file.write_text(json.dumps(batch, ensure_ascii=False))
        pages.extend(batch)
    tmp = args.output.with_suffix(".tmp")
    tmp.write_text(json.dumps({"query": {"pages": pages}}, ensure_ascii=False))
    tmp.replace(args.output)


if __name__ == "__main__":
    main()
