"""Measure the built-in slot example route without making provider calls."""

import argparse
import asyncio
import json
import math
import time
from collections import Counter
from pathlib import Path

import httpx

PAYLOAD = {
    "question": "슬롯별 CPU 쿨러 높이 제한",
    "mode": "slot_example",
    "product": "SSUPD Meshlicious",
}


def latency_summary(seconds):
    milliseconds = sorted(value * 1000 for value in seconds)
    if not milliseconds:
        return None

    def quantile(fraction):
        return round(milliseconds[math.ceil(len(milliseconds) * fraction) - 1], 2)

    return {"p50": quantile(0.5), "p95": quantile(0.95), "p99": quantile(0.99)}


async def probe(url, workers, seconds, pause):
    status_ms = {}
    codes = Counter()
    generations = set()
    attempted = 0
    async with httpx.AsyncClient(base_url=url, timeout=10) as client:
        health = (await client.get("/health")).raise_for_status().json()
        warm = (
            (await client.post("/v1/queries", json=PAYLOAD)).raise_for_status().json()
        )
        assert warm["limits"]["reserved_provider_calls"] == 0
        start = time.monotonic()
        stop = start + seconds

        async def worker():
            nonlocal attempted
            while (started := time.monotonic()) < stop:
                attempted += 1
                try:
                    response = await client.post("/v1/queries", json=PAYLOAD)
                except httpx.HTTPError as exc:
                    status_ms.setdefault("transport", []).append(
                        time.monotonic() - started
                    )
                    codes[type(exc).__name__] += 1
                else:
                    status_ms.setdefault(str(response.status_code), []).append(
                        time.monotonic() - started
                    )
                    data = response.json()
                    if response.status_code == 200:
                        assert data["limits"]["reserved_provider_calls"] == 0
                        assert data["status"] == "answered"
                        assert "73 mm" in data["answer"] and "53 mm" in data["answer"]
                        assert data["request_id"] == response.headers["x-request-id"]
                        generations.add(data.get("source", {}).get("generation"))
                    else:
                        codes[data.get("code", "unknown")] += 1
                if pause:
                    await asyncio.sleep(pause)

        await asyncio.gather(*(worker() for _ in range(workers)))
        elapsed = time.monotonic() - start
    return {
        "health": health,
        "workers": workers,
        "elapsed_seconds": round(elapsed, 2),
        "pause_seconds": pause,
        "attempts": attempted,
        "status_counts": {key: len(values) for key, values in status_ms.items()},
        "latency_ms": {
            key: latency_summary(values) for key, values in status_ms.items()
        },
        "error_codes": dict(codes),
        "generations": sorted(generations, key=str),
        "provider_calls_per_success": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8768")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--duration", type=float, default=900)
    parser.add_argument("--pause", type=float, default=0.25)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if (
        not 1 <= args.workers <= 64
        or not 1 <= args.duration <= 3600
        or not 0 <= args.pause <= 5
    ):
        parser.error("invalid workload")
    result = asyncio.run(probe(args.url, args.workers, args.duration, args.pause))
    output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with args.output.open("x") as file:
            file.write(output)
    print(output, end="")
    if (
        set(result["status_counts"]) - {"200", "429"}
        or "200" not in result["status_counts"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
