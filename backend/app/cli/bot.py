"""부품 수집 봇 수동 실행 (Celery 워커 없이 현재 프로세스에서 작업을 돌린다).

python -m app.cli.bot once    # manifest 동기화 → source 1건 파싱 → 제품 1건 ingest
python -m app.cli.bot drain   # 오늘 AI 호출 한도가 떨어질 때까지 계속
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from app.bot import products, sources
from app.bot.drafts import bot_draft_stats, list_bot_drafts
from app.bot.tasks import ingest_product_draft_task, parse_danawa_source_task
from app.storage.usage import bot_ingest_budget_remaining, get_bot_ingest_calls_today

IDLE_SLEEP_SEC = 2
DRAIN_STALE_SEC = 300


def _dump(label: str, value) -> None:
    print(f"{label}: {json.dumps(value, ensure_ascii=False)}", flush=True)


def _parse_next_source() -> dict | None:
    source_id = sources.dequeue_next_source_for_parse()
    if not source_id or not sources.mark_source_running(source_id):
        return None
    return parse_danawa_source_task.apply(kwargs={"source_id": source_id}).result


def _ingest_next_product() -> dict | None:
    product_id = products.dequeue_next_product()
    if not product_id or not products.mark_product_running(product_id):
        return None
    return ingest_product_draft_task.apply(kwargs={"product_id": product_id}).result


def run_once() -> int:
    _dump("added_sources", sources.sync_manifest_to_redis(force=True))
    _dump("parse", _parse_next_source())
    _dump("product_stats", products.product_queue_stats())

    result = _ingest_next_product()
    _dump("ingest", result)
    _dump("draft_stats", bot_draft_stats())
    for draft in list_bot_drafts(limit=3):
        print(f"- {draft['draft_id']} {draft['page_title']} coverage={draft['coverage_pct']}")
    return 0 if result and result.get("status") == "success" else 1


def _requeue_parsed_sources() -> None:
    """제품 대기열이 비었을 때 TTL을 기다리지 않고 모든 source를 다시 파싱 대상으로 올린다."""
    for source in sources.list_sources(status=sources.STATUS_PARSED, limit=1000):
        sources.set_source_status(source["source_id"], sources.STATUS_PENDING)


def run_drain(*, max_cycles: int = 2000) -> int:
    sources.sync_manifest_to_redis(force=True)
    stats = {"cycles": 0, "parsed_sources": 0, "success": 0, "skipped": 0, "failed": 0}

    while stats["cycles"] < max_cycles and bot_ingest_budget_remaining() > 0:
        stats["cycles"] += 1
        sources.recover_stale_running_sources(stale_sec=DRAIN_STALE_SEC)
        products.recover_stale_running_products(stale_sec=DRAIN_STALE_SEC)

        if parsed := _parse_next_source():
            stats["parsed_sources"] += parsed.get("status") == "success"
            continue

        result = _ingest_next_product()
        if result is None:
            if products.product_queue_stats()["pending_queue_depth"] == 0:
                if not stats["success"] and not stats["parsed_sources"] and stats["cycles"] > 1:
                    break
                _requeue_parsed_sources()
            time.sleep(IDLE_SLEEP_SEC)
            continue

        status = result.get("status")
        key = status if status in ("success", "skipped") else "failed"
        stats[key] += 1
        if key == "success" and stats["success"] % 10 == 0:
            _dump("progress", {**stats, "remaining": bot_ingest_budget_remaining()})

    _dump(
        "final",
        {
            **stats,
            "remaining": bot_ingest_budget_remaining(),
            "calls_today": get_bot_ingest_calls_today(),
            "products": products.product_queue_stats(),
            "sources": sources.source_queue_stats(),
            "drafts": bot_draft_stats(),
        },
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=("once", "drain"))
    args = parser.parse_args()
    return run_once() if args.command == "once" else run_drain()


if __name__ == "__main__":
    sys.exit(main())
