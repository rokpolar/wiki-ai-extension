#!/usr/bin/env python3
"""Offline collection/cache benchmark. Every case uses a fresh temporary SQLite DB.

Run with the backend dependency venv, e.g.:
  /tmp/sffwiki-collection-venv/bin/python scripts/bench_collection.py --output /tmp/collection-bench.json
No network, wiki, model or production database access is performed.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import socket
import threading
from datetime import datetime, timezone
from importlib.metadata import version
import json
import math
import os
import platform
import resource
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def rss_bytes():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


def fixture(dataset, total):
    started = time.perf_counter()
    with dataset.connect() as conn:
        dataset._initialize(conn)
        for offset in range(0, total, 1000):
            snapshots, outcomes = [], []
            for index in range(offset, min(total, offset + 1000)):
                product_id = f"cpu:benchmark:{index % 1000:04}"
                record = {
                    "product_id": product_id,
                    "category": "cpu",
                    "manufacturer": "Fixture",
                    "model": product_id,
                    "fields": {
                        "cores": {"value": index % 32 + 1, "source_ids": ["s1"]}
                    },
                    "configurations": [
                        {
                            "name": "stock",
                            "condition": "65 W",
                            "power": {"value": 65, "source_ids": ["s1"]},
                        }
                    ],
                    "sources": [
                        {
                            "source_id": "s1",
                            "url": "https://example.invalid/spec",
                            "applies_to": {"model": product_id},
                        }
                    ],
                }
                sid = f"snapshot_{index:08}"
                snapshots.append(
                    (
                        sid,
                        "bench",
                        product_id,
                        dataset._json(record),
                        "== Fixture ==\n"
                        + "Observed model-specific data. " * 40
                        + '<ref name="s1"/>',
                        '{"mode":"publish"}',
                        index // 1000,
                    )
                )
                outcomes.append(
                    (
                        f"outcome_{index:08}",
                        "bench",
                        sid,
                        dataset._json(
                            {
                                "publication_verified": True,
                                "published": True,
                                "revision_id": index + 1,
                                "draft_id": f"draft_{index}",
                                "content_action": "created",
                            }
                        ),
                        dataset._json(
                            {
                                "included": True,
                                "verified": True,
                                "included_verified": True,
                                "filename": "Fixture.jpg",
                                "checked_revision_id": index + 1,
                            }
                        ),
                        index // 1000,
                    )
                )
            conn.executemany(
                "INSERT INTO dataset_snapshots VALUES (?,?,?,?,?,?,?)", snapshots
            )
            conn.executemany(
                "INSERT INTO dataset_outcomes VALUES (?,?,?,?,?,?)", outcomes
            )
    return time.perf_counter() - started


def measure(dataset, operation, repeats):
    timings, decode_counts, decoded_bytes = [], [], []
    original_loads = json.loads
    operation()  # Warm-up excludes initialization and first query compilation.
    for _ in range(repeats):
        stats = [0, 0]

        def counted(value, *args, **kwargs):
            stats[0] += 1
            stats[1] += len(value.encode("utf-8") if isinstance(value, str) else value)
            return original_loads(value, *args, **kwargs)

        started = time.perf_counter()
        with patch.object(dataset.json, "loads", counted):
            operation()
        timings.append((time.perf_counter() - started) * 1000)
        decode_counts.append(stats[0])
        decoded_bytes.append(stats[1])
    return {
        "p50_ms": round(statistics.median(timings), 3),
        "p95_ms": round(sorted(timings)[math.ceil(0.95 * len(timings)) - 1], 3),
        "json_decodes_per_call": decode_counts,
        "decoded_bytes_per_call": decoded_bytes,
        "process_peak_rss_bytes": rss_bytes(),
        "samples": repeats,
        "timings_ms": [round(value, 6) for value in timings],
    }


def query_plan(dataset, products):
    if hasattr(dataset, "_snapshot_selection"):
        selection, parameters = dataset._snapshot_selection("bench", products)
        with dataset.connect() as conn:
            plan = [
                row[3]
                for row in conn.execute("EXPLAIN QUERY PLAN " + selection, parameters)
            ]
        return plan, "_snapshot_selection (snapshot selection only)"
    statements = []
    real_connect = dataset.connect

    @contextmanager
    def traced():
        with real_connect() as conn:
            conn.set_trace_callback(statements.append)
            yield conn

    with patch.object(dataset, "connect", traced):
        dataset.export_rows("bench", product_ids=products)
    selects = dict.fromkeys(
        statement
        for statement in statements
        if statement.lstrip().upper().startswith("SELECT")
    )
    with real_connect() as conn:
        plan = [
            row[3]
            for statement in selects
            for row in conn.execute("EXPLAIN QUERY PLAN " + statement)
        ]
    return (
        plan,
        "legacy fallback: actual traced export SELECTs (snapshots and outcomes)",
    )


def event_loop_probe(repeats):
    """Invoke the real registered tool with a 100ms fake TemplateData read."""
    from mcp.server import MCPServer
    from app.mcp_server import context as tools

    server = MCPServer("offline-benchmark")
    tools.register_tools(server)
    tool = server._tool_manager._tools["create_wiki_page"]
    heartbeat_ms, tool_ms, on_loop = [], [], []
    state = {}

    def slow_read(_):
        state["io_thread"] = threading.get_ident()
        time.sleep(0.1)
        return None

    async def once():
        state["loop_thread"] = threading.get_ident()
        start = time.perf_counter()

        async def heartbeat():
            await asyncio.sleep(0.005)
            return (time.perf_counter() - start) * 1000

        timer = asyncio.create_task(heartbeat())
        await asyncio.sleep(0)
        result = await tool.run(
            {
                "page_title": "Offline benchmark",
                "template_name": "CPU",
                "fields": {},
                "body_wikitext": "",
            },
            context=None,
        )
        assert result["saved"] is False, "Probe must stop before any storage/wiki write"
        return await timer, (time.perf_counter() - start) * 1000

    with patch.object(
        tools,
        "_write_session",
        lambda: tools.WikiSession(username="bench", wiki_cookies={}),
    ), patch.object(tools, "get_template_data", slow_read), patch.object(
        tools, "validate_draft", lambda *a, **kw: {"ok": False, "offline_probe": True}
    ):
        asyncio.run(once())
        for _ in range(repeats):
            heartbeat, elapsed = asyncio.run(once())
            heartbeat_ms.append(heartbeat)
            tool_ms.append(elapsed)
            on_loop.append(state["io_thread"] == state["loop_thread"])
    return {
        "injected_sync_io_ms": 100,
        "heartbeat_target_ms": 5,
        "heartbeat_p50_ms": round(statistics.median(heartbeat_ms), 3),
        "heartbeat_p95_ms": round(
            sorted(heartbeat_ms)[math.ceil(0.95 * repeats) - 1], 3
        ),
        "heartbeat_samples_ms": [round(value, 6) for value in heartbeat_ms],
        "tool_samples_ms": [round(value, 6) for value in tool_ms],
        "io_on_event_loop": on_loop,
        "saved": False,
        "scope": "registered create_wiki_page Tool.run only; fake synchronous read; no Redis/filter timing",
    }


def worker(total, repeats):
    from app.dataset import dataset
    from app.core.config import settings
    from app.integrations.http import FetchResult
    from app.sources import cache

    with tempfile.TemporaryDirectory(
        prefix="sffwiki-offline-benchmark-", dir="/tmp"
    ) as scratch:
        settings.PLUGIN_DB_PATH = str(Path(scratch) / "isolated.sqlite3")
        creation = fixture(dataset, total)
        baseline = rss_bytes()
        results = {}
        for count in (1, 20):
            products = [f"cpu:benchmark:{index:04}" for index in range(count)]
            results[f"selected_{count}"] = measure(
                dataset,
                lambda: dataset.export_rows("bench", product_ids=products),
                repeats,
            )
            plan, origin = query_plan(dataset, products)
            results[f"selected_{count}"].update(sql_plan=plan, sql_plan_origin=origin)
        results["status"] = measure(dataset, lambda: dataset.status("bench"), repeats)
        with patch.object(
            cache, "fetch", lambda url: FetchResult(url, 200, {}, b"x" * 65536)
        ), patch.object(cache, "_pace", lambda host: None):
            cache.cached_fetch("https://example.invalid/cache-hot")
            statements = []
            real_connect = cache.connect

            @contextmanager
            def traced():
                with real_connect() as conn:
                    conn.set_trace_callback(statements.append)
                    yield conn

            with patch.object(cache, "connect", traced):
                results["cache_hot_64k"] = measure(
                    dataset,
                    lambda: cache.cached_fetch("https://example.invalid/cache-hot"),
                    repeats,
                )
            with real_connect() as conn:
                has_totals = (
                    conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_cache_totals'"
                    ).fetchone()
                    is not None
                )
                has_stored_bytes = any(
                    row[1] == "stored_bytes"
                    for row in conn.execute("PRAGMA table_info(source_cache)")
                )
                byte_expr = (
                    "stored_bytes"
                    if has_stored_bytes
                    else "length(CAST(result_json AS BLOB))"
                )
                recomputed = conn.execute(
                    f"SELECT COUNT(*),COALESCE(SUM({byte_expr}),0) FROM source_cache"
                ).fetchone()
                totals = (
                    conn.execute(
                        "SELECT items,bytes FROM source_cache_totals WHERE id=1"
                    ).fetchone()
                    if has_totals
                    else recomputed
                )
                live_bytes = recomputed[1]
            results["cache_hot_64k"].update(
                cache_accounting_mode="tracked_totals"
                if has_totals
                else "legacy fallback: recomputed result_json byte lengths",
                logical_cache_items=totals[0],
                logical_cache_bytes=totals[1],
                recomputed_stored_bytes=live_bytes,
                begin_immediate_count=sum(
                    "BEGIN IMMEDIATE" in statement for statement in statements
                ),
            )
        results["event_loop_probe"] = event_loop_probe(repeats)
        return {
            "snapshots": total,
            "products": min(total, 1000),
            "fixture_seconds": round(creation, 3),
            "sqlite_file_bytes": os.path.getsize(settings.PLUGIN_DB_PATH),
            "fixture_peak_rss_bytes": baseline,
            "measurements": results,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-root", type=Path, default=ROOT / "backend")
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 10000, 100000])
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.repeats < 2 or any(size < 20 for size in args.sizes):
        parser.error("at least two repetitions and >=20 snapshots required")
    backend_root = args.backend_root.resolve()
    if not (backend_root / "app/dataset/dataset.py").is_file():
        parser.error("--backend-root must contain app/dataset/dataset.py")
    sys.path.insert(0, str(backend_root))
    if args.worker:

        def reject_network(*args, **kwargs):
            raise AssertionError(
                "Network access is forbidden in this offline fixture benchmark"
            )

        with patch.object(socket, "getaddrinfo", reject_network), patch.object(
            socket.socket, "connect", reject_network
        ), patch.object(socket, "create_connection", reject_network):
            result = worker(args.worker, args.repeats)
        print(json.dumps(result))
        return
    report = {
        "provenance": {
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "backend_root": str(backend_root),
            "backend_source": "working_tree"
            if backend_root == (ROOT / "backend").resolve()
            else "isolated_archive",
            "fixture": "same deterministic fixture(): 1000 products, one outcome per snapshot, 64KiB fake cache body",
            "git_head_at_run": subprocess.check_output(
                ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
            ).strip(),
            "source_sha256": {
                name: hashlib.sha256((backend_root / name).read_bytes()).hexdigest()
                for name in (
                    "app/dataset/dataset.py",
                    "app/sources/cache.py",
                    "app/mcp_server/context.py",
                )
            },
            "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "network": "socket.getaddrinfo/socket.connect/create_connection blocked in workers",
            "storage": "fresh /tmp SQLite fixtures only; deleted after each size",
        },
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "sqlite": sqlite3.sqlite_version,
            "packages": {
                name: version(name)
                for name in ("mcp", "fastapi", "pydantic", "jsonschema")
            },
            "timer": "perf_counter; warmed queries; isolated subprocess per fixture size",
            "rss": "getrusage process high-water mark, including fixture creation; not per-call allocation",
        },
        "cases": [],
    }
    for size in args.sizes:
        completed = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--backend-root",
                str(backend_root),
                "--worker",
                str(size),
                "--repeats",
                str(args.repeats),
            ],
            check=True,
            text=True,
            capture_output=True,
            timeout=300,
        )
        report["cases"].append(json.loads(completed.stdout))
        print(f"Completed {size} isolated snapshots", file=sys.stderr)
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n")
    else:
        print(output)


if __name__ == "__main__":
    main()
