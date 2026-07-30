"""Backward compatibility shim — v4는 bot.sources / bot.products 사용."""

from bot.manifest import load_manifest, manifest_path, trusted_domains_for_source
from bot.sources import (  # noqa: F401
    SOURCE_DLQ_KEY,
    SOURCE_PENDING_KEY,
    bot_queue_stats,
    dequeue_next_source_for_parse,
    get_source,
    list_sources,
    mark_source_failed,
    mark_source_parsed,
    mark_source_running,
    recover_stale_running_sources,
    set_source_status,
    source_queue_stats,
    sync_manifest_to_redis,
)

bot_queue_stats = source_queue_stats

# legacy names
dequeue_next_seed = dequeue_next_source_for_parse
get_seed = get_source
list_seeds = list_sources
mark_seed_running = mark_source_running
mark_seed_failed = mark_source_failed
mark_seed_draft_ready = lambda *a, **k: None  # products handle draft_ready
recover_stale_running_seeds = recover_stale_running_sources
