#!/usr/bin/env python3
"""AI 일일 한도가 소진될 때까지 봇 수집을 연속 실행한다."""

from __future__ import annotations

import json
import sys
import time

from app.bot.drafts import bot_draft_stats
from app.bot.products import product_queue_stats, recover_stale_running_products
from app.bot.sources import (
    dequeue_next_source_for_parse,
    list_sources,
    mark_source_running,
    recover_stale_running_sources,
    source_queue_stats,
    sync_manifest_to_redis,
)
from app.storage.usage import bot_ingest_budget_remaining, get_bot_ingest_calls_today
from app.worker import ingest_product_draft_task, parse_danawa_source_task


def _force_reparse_new_sources() -> int:
    """manifest에 새로 추가된 source를 파싱 대기 상태로 올린다."""
    from app.bot.sources import set_source_status

    queued = 0
    for source in list_sources(limit=100):
        if source.get("status") == "parsed" and int(source.get("products_found") or 0) == 0:
            set_source_status(source["source_id"], "pending")
            queued += 1
        elif source.get("source_id", "").endswith(("-p2", "-p3", "-p4", "-p5")):
            if source.get("status") == "parsed":
                last = int(source.get("last_parsed_at") or 0)
                if last == 0:
                    set_source_status(source["source_id"], "pending")
                    queued += 1
    return queued


def run_until_budget_exhausted(*, max_cycles: int = 2000) -> dict:
    sync_manifest_to_redis(force=True)
    _force_reparse_new_sources()

    stats = {
        "parsed_sources": 0,
        "ingested_ok": 0,
        "ingested_skipped": 0,
        "ingested_failed": 0,
        "cycles": 0,
    }

    for cycle in range(max_cycles):
        stats["cycles"] = cycle + 1
        remaining = bot_ingest_budget_remaining()
        if remaining <= 0:
            break

        recover_stale_running_sources(stale_sec=300)
        recover_stale_running_products(stale_sec=300)

        source_id = dequeue_next_source_for_parse()
        if source_id and mark_source_running(source_id):
            result = parse_danawa_source_task.apply(kwargs={"source_id": source_id}).result
            if result.get("status") == "success":
                stats["parsed_sources"] += 1
            continue

        from app.bot.products import dequeue_next_product, mark_product_running

        product_id = dequeue_next_product()
        if not product_id or not mark_product_running(product_id):
            if product_queue_stats().get("pending_queue_depth", 0) == 0:
                # 모든 source 재파싱 시도 (TTL 만료 대기 없이 페이지 소진 시)
                for src in list_sources(limit=100):
                    if src.get("status") == "parsed":
                        from app.bot.sources import set_source_status

                        set_source_status(src["source_id"], "pending")
                if cycle > 0 and stats["ingested_ok"] == 0 and stats["parsed_sources"] == 0:
                    break
            time.sleep(2)
            continue

        result = ingest_product_draft_task.apply(kwargs={"product_id": product_id}).result
        status = result.get("status")
        if status == "success":
            stats["ingested_ok"] += 1
        elif status == "skipped":
            stats["ingested_skipped"] += 1
        else:
            stats["ingested_failed"] += 1

        if stats["ingested_ok"] % 10 == 0 and stats["ingested_ok"]:
            print(
                json.dumps(
                    {
                        "cycle": stats["cycles"],
                        "remaining": bot_ingest_budget_remaining(),
                        **stats,
                        "products": product_queue_stats(),
                        "drafts": bot_draft_stats(),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )

    stats["remaining_budget"] = bot_ingest_budget_remaining()
    stats["calls_today"] = get_bot_ingest_calls_today()
    stats["products"] = product_queue_stats()
    stats["sources"] = source_queue_stats()
    stats["drafts"] = bot_draft_stats()
    return stats


def main() -> int:
    print("=== bot bulk ingest until daily limit ===", flush=True)
    print("budget:", bot_ingest_budget_remaining(), flush=True)
    final = run_until_budget_exhausted()
    print(json.dumps(final, ensure_ascii=False, indent=2), flush=True)
    return 0 if final.get("remaining_budget", 0) >= 0 else 1


if __name__ == "__main__":
    sys.exit(main())
