"""Build and activate validated generations from anonymous public metadata."""

import argparse
import json
import os
import time
from pathlib import Path

from sffwiki_rag.generations import GenerationStore
from sffwiki_rag.wiki_source import WikiSource


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--seed", type=Path)
    parser.add_argument(
        "--vectors", action="store_true", help="Build paired vectors; uses OpenAI embeddings"
    )
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--interval", type=float, help="Poll repeatedly; otherwise run once")
    parser.add_argument("--full-interval", type=float, help="Use recent changes between full reconciliations")
    parser.add_argument(
        "--rollback", help="Activate a recorded generation without resetting visibility"
    )
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        load_dotenv(args.env_file)
    store = GenerationStore(args.root, os.getenv("RAG_VISIBILITY_MAX_AGE_SECONDS", "300"))
    full_interval = args.full_interval
    if full_interval is None and (configured := os.getenv("RAG_FULL_RECONCILE_SECONDS")):
        full_interval = float(configured)
    if full_interval is not None and not 0 < full_interval < store.max_age:
        parser.error("full reconciliation interval must be positive and below visibility TTL")

    def build_vectors(index, target):
        from sffwiki_rag.dense import build
        from sffwiki_rag.query import openai_key

        key = openai_key()
        if not key:
            raise ValueError("embedding credentials missing")
        build(index, target, key, cache_path=store.root / "embedding-cache.sqlite")

    if args.rollback:
        print(store.rollback(args.rollback))
        return
    if args.seed:
        store.seed(json.loads(args.seed.read_text())["query"]["pages"])
    if args.interval is not None and not 5 <= args.interval <= 3600:
        parser.error("interval must be between 5 and 3600 seconds")
    source = WikiSource()
    try:
        while True:
            try:
                before = source.calls
                result = store.sync(
                    source, vector_builder=build_vectors if args.vectors else None,
                    full_interval=full_interval,
                )
                print(
                    json.dumps({
                        "status": "activated", **result, "source_requests": source.calls,
                        "requests_this_poll": source.calls - before,
                    }),
                    flush=True,
                )
            except Exception as exc:
                print(json.dumps({"status": "failed", "error": type(exc).__name__}), flush=True)
                if args.interval is None:
                    raise
            if args.interval is None:
                break
            time.sleep(args.interval)
    finally:
        source.close()


if __name__ == "__main__":
    main()
