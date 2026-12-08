"""Bound query admission independently of Starlette's shared worker pool."""

import math
import os
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sffwiki_rag.budget import BudgetExceeded, QueryBudget, budget_scope
from sffwiki_rag.transport import BudgetTransport
from sffwiki_rag.usage import UsageLedger


class QueryCapacityExceeded(Exception):
    pass


class ClientQueryCapacityExceeded(Exception):
    pass


@dataclass(frozen=True)
class ServingSettings:
    timeout_seconds: float = 60
    max_provider_calls: int = 6
    max_concurrent_queries: int = 4
    max_queries_per_client: int | None = None

    def __post_init__(self):
        if (
            type(self.timeout_seconds) not in (int, float)
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("RAG_QUERY_TIMEOUT_SECONDS must be finite and positive")
        for field, value in (
            ("RAG_MAX_PROVIDER_CALLS", self.max_provider_calls),
            ("RAG_MAX_CONCURRENT_QUERIES", self.max_concurrent_queries),
        ):
            if type(value) is not int or not 1 <= value <= 64:
                raise ValueError(f"{field} must be an integer between 1 and 64")
        limit = self.max_queries_per_client
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 64):
            raise ValueError("RAG_MAX_CONCURRENT_QUERIES_PER_CLIENT must be between 1 and 64")

    @classmethod
    def from_env(cls):
        per_client = os.getenv("RAG_MAX_CONCURRENT_QUERIES_PER_CLIENT")
        return cls(
            timeout_seconds=float(os.getenv("RAG_QUERY_TIMEOUT_SECONDS", "60")),
            max_provider_calls=int(os.getenv("RAG_MAX_PROVIDER_CALLS", "6")),
            max_concurrent_queries=int(os.getenv("RAG_MAX_CONCURRENT_QUERIES", "4")),
            max_queries_per_client=int(per_client) if per_client else None,
        )


class QueryRuntime:
    def __init__(self, settings, transport=None, metrics=None):
        self.settings = settings
        self.metrics = metrics
        self.ledger = UsageLedger.from_env()
        self.transport = transport or BudgetTransport(settings.max_concurrent_queries)
        self._pool = ThreadPoolExecutor(
            max_workers=settings.max_concurrent_queries, thread_name_prefix="rag-query"
        )
        self._gate = threading.BoundedSemaphore(settings.max_concurrent_queries)
        self._lock = threading.Lock()
        self._active = set()
        self._client_active = Counter()
        self._closed = False

    def submit(self, request_id, function, *, client=b""):
        with self._lock:
            if self._closed:
                raise BudgetExceeded("service_stopping")
            client_limit = self.settings.max_queries_per_client
            if client_limit is not None and self._client_active[client] >= client_limit:
                raise ClientQueryCapacityExceeded
            if not self._gate.acquire(blocking=False):
                raise QueryCapacityExceeded
            budget = QueryBudget(
                request_id,
                self.settings.timeout_seconds,
                self.settings.max_provider_calls,
                self.transport,
                self.ledger,
                self.metrics,
            )
            self._active.add(budget)
            if client_limit is not None:
                self._client_active[client] += 1
            try:
                future = self._pool.submit(self._run, budget, function)
            except BaseException:
                self._release(budget, client)
                raise

        def release(_):
            with self._lock:
                self._release(budget, client)

        future.add_done_callback(release)
        return budget, future

    def _release(self, budget, client):
        self._active.remove(budget)
        if client in self._client_active:
            self._client_active[client] -= 1
            if not self._client_active[client]:
                del self._client_active[client]
        self._gate.release()

    @staticmethod
    def _run(budget, function):
        with budget_scope(budget):
            budget.check()
            return function()

    def activity(self):
        with self._lock:
            return {
                "active_queries": len(self._active),
                "query_slots": self.settings.max_concurrent_queries,
                "per_client_slots": self.settings.max_queries_per_client,
            }

    def close(self):
        with self._lock:
            self._closed = True
            active = tuple(self._active)
        for budget in active:
            budget.cancel("service_stopping")
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.transport.close()
