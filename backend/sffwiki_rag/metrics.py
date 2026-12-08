"""Bounded process metrics for request outcomes and actual provider calls."""

import asyncio
import threading
import time
from bisect import bisect_left
from collections import Counter
from pathlib import Path

from sffwiki_rag.ingress import intake_bucket

BUCKETS_MS = (25, 50, 100, 250, 500, 1000, 2000, 4000, 8000, 16000, 32000, 60000)
QUERY_STATES = {"answered", "partial", "needs_clarification", "insufficient_evidence"}
STAGES = {"generation", "review", "rerank", "embedding"}


class Duration:
    def __init__(self):
        self.counts = [0] * (len(BUCKETS_MS) + 1)
        self.total_ms = 0.0

    def add(self, duration):
        self.counts[bisect_left(BUCKETS_MS, duration)] += 1
        self.total_ms += duration

    def snapshot(self):
        return {"counts": list(self.counts), "sum_ms": round(self.total_ms, 2)}


class ProcessMetrics:
    def __init__(self, error_codes):
        self._errors = frozenset(error_codes)
        self._lock = threading.Lock()
        self._started = time.monotonic()
        self._http = {}
        self._codes = Counter()
        self._query = Counter()
        self._provider = {}

    def http(self, route, status, code, duration, observation):
        with self._lock:
            key = f"{route}/{status}"
            histogram = self._http.get(key)
            if histogram is None:
                histogram = self._http[key] = Duration()
            histogram.add(duration)
            if code is not None:
                self._codes[f"{route}/{code if code in self._errors else 'other'}"] += 1
            if status == 200 and observation:
                outcome, replayed, retry, new_evidence = observation
                self._query[outcome if outcome in QUERY_STATES else "other"] += 1
                self._query["replayed"] += int(replayed)
                self._query["retrieval_retries"] += int(retry)
                self._query["retrieval_retries_with_new_evidence"] += int(new_evidence)

    def provider(self, event, reported_tokens):
        stage = (
            "embedding" if event["action"] == "embedding_call" else event.get("stage")
        )
        stage = stage if stage in STAGES else "other"
        status = event.get("http_status")
        if status == 429:
            outcome = "rate_limited"
        elif event.get("error"):
            outcome = "error"
        elif isinstance(status, int) and 200 <= status < 300:
            outcome = "http_success"
        else:
            outcome = "http_error"
        with self._lock:
            entry = self._provider.get(stage)
            if entry is None:
                entry = self._provider[stage] = (Counter(), Duration())
            counts, latency = entry
            counts[outcome] += 1
            counts["unreported_usage"] += int(reported_tokens is None)
            counts["reported_tokens"] += reported_tokens or 0
            latency.add(event["latency_ms"])

    def snapshot(self):
        with self._lock:
            return {
                "schema_version": 1,
                "uptime_seconds": round(time.monotonic() - self._started, 2),
                "bucket_upper_bounds_ms": list(BUCKETS_MS),
                "http": {
                    key: value.snapshot() for key, value in sorted(self._http.items())
                },
                "errors": dict(self._codes),
                "queries": dict(self._query),
                "provider": {
                    key: {"counters": dict(counters), "latency": latency.snapshot()}
                    for key, (counters, latency) in sorted(self._provider.items())
                },
            }


def query_observation(result, replayed):
    retries = (
        [
            event
            for event in result.get("trace", ())
            if event.get("action") == "retrieve_product_details"
        ]
        if not replayed
        else []
    )
    return (
        result.get("status"),
        replayed,
        bool(retries),
        any(e.get("added_ids") for e in retries),
    )


def metrics_token(path):
    with Path(path).open("rb") as token_file:
        token = token_file.read(257).strip()
    if not 32 <= len(token) <= 256 or any(value < 33 or value > 126 for value in token):
        raise ValueError("metrics credential must be 32 to 256 printable ASCII bytes")
    return token


class ObserveHTTP:
    def __init__(self, app, *, metrics):
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope, receive, send):
        if not (route := intake_bucket(scope)):
            return await self.app(scope, receive, send)

        started = time.monotonic()
        status = None
        error = None
        completed = False

        async def observe(message):
            nonlocal status, error, completed
            await send(message)
            if message["type"] == "http.response.start":
                status = message["status"]
                for name, value in message.get("headers", ()):
                    if name == b"x-rag-error-code":
                        error = value.decode("ascii", "replace")
            if message["type"] == "http.response.body" and not message.get(
                "more_body", False
            ):
                completed = True

        try:
            return await self.app(scope, receive, observe)
        except asyncio.CancelledError:
            raise
        except Exception:
            if status is None:
                status = 500
                completed = True
            raise
        finally:
            self.metrics.http(
                route,
                status if completed and status is not None else "aborted",
                error,
                (time.monotonic() - started) * 1000,
                scope.get("state", {}).get("rag_observation"),
            )
