#!/usr/bin/env python3
"""봇 ingest 1사이클 수동 실행: sync → parse → ingest 1건."""

from __future__ import annotations

import json
import sys

from app.bot.drafts import bot_draft_stats, list_bot_drafts
from app.bot.products import dequeue_next_product, list_products, product_queue_stats
from app.bot.sources import (
    dequeue_next_source_for_parse,
    source_queue_stats,
    sync_manifest_to_redis,
)
from app.worker import ingest_product_draft_task, parse_danawa_source_task


def main() -> int:
    print("=== 1) manifest sync ===")
    added = sync_manifest_to_redis(force=True)
    print("added_sources:", added)
    print("source_stats:", json.dumps(source_queue_stats(), ensure_ascii=False))

    source_id = dequeue_next_source_for_parse()
    print("source_id:", source_id)
    if not source_id:
        print("NO_SOURCE_TO_PARSE — skipping to ingest existing pending products")
    else:
        print("\n=== 2) parse danawa source ===")
        parse_result = parse_danawa_source_task.apply(kwargs={"source_id": source_id})
        print("parse:", parse_result.result)
    print("product_stats:", json.dumps(product_queue_stats(), ensure_ascii=False))
    pending = list_products(status="pending", limit=5)
    print("pending_sample:", [p.get("page_title") for p in pending])

    print("\n=== 3) ingest one product (OpenRouter) ===")
    product_id = dequeue_next_product()
    print("product_id:", product_id)
    if not product_id:
        print("NO_PENDING_PRODUCT")
        return 1

    ingest_result = ingest_product_draft_task.apply(kwargs={"product_id": product_id})
    print("ingest:", ingest_result.result)

    print("\n=== 4) results ===")
    print("draft_stats:", json.dumps(bot_draft_stats(), ensure_ascii=False))
    for draft in list_bot_drafts(limit=3):
        print(
            "- draft:",
            draft.get("draft_id"),
            draft.get("page_title"),
            "coverage=",
            draft.get("coverage_pct"),
        )
    return 0 if ingest_result.result.get("status") == "success" else 2


if __name__ == "__main__":
    sys.exit(main())
