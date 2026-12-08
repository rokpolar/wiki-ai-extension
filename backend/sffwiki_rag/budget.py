"""Request-scoped admission, call reservations and cooperative cancellation."""

import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

import requests

from sffwiki_rag.usage import UsageRejected, token_reservation

_CURRENT = ContextVar("rag_query_budget", default=None)


class BudgetExceeded(requests.RequestException):
    def __init__(self, code, retry_after=None):
        self.code = code
        self.retry_after = retry_after
        super().__init__(code)


class QueryBudget:
    def __init__(self, request_id, timeout_seconds, max_calls, transport, ledger=None, metrics=None):
        self.request_id = request_id
        self.timeout_seconds = timeout_seconds
        self.max_calls = max_calls
        self.transport = transport
        self.ledger = ledger
        self.metrics = metrics
        self.deadline = time.monotonic() + timeout_seconds
        self._lock = threading.Lock()
        self._cancelled = None
        self._reserved = 0
        self._pending = set()
        self._completed = []

    def remaining(self):
        return max(0, self.deadline - time.monotonic())

    def _check_locked(self):
        if self._cancelled:
            raise BudgetExceeded(self._cancelled)
        if self.remaining() <= 0:
            raise BudgetExceeded("query_deadline_exceeded")

    def check(self):
        with self._lock:
            self._check_locked()

    def reserve_call(self, payload):
        with self._lock:
            self._check_locked()
            if self._reserved >= self.max_calls:
                raise BudgetExceeded("provider_call_budget_exhausted")
            self._reserved += 1
        if self.ledger is None:
            return None
        try:
            # SQLite may wait for a peer writer. Keep cancellation outside that lock.
            return self.ledger.reserve(token_reservation(payload), check=self.check)
        except Exception as exc:
            with self._lock:
                self._reserved -= 1
            if isinstance(exc, UsageRejected):
                raise BudgetExceeded(exc.code, exc.retry_after) from exc
            raise

    def attach(self, future):
        with self._lock:
            try:
                self._check_locked()
            except BudgetExceeded:
                future.cancel()
                raise
            self._pending.add(future)

    def detach(self, future):
        with self._lock:
            self._pending.discard(future)

    def cancel(self, code="query_cancelled"):
        with self._lock:
            self._cancelled = self._cancelled or code
            pending = tuple(self._pending)
        for future in pending:
            future.cancel()

    def record_call(self, event, ticket=None):
        # Keep only validated usage counters; never retain a payload or header.
        tokens = event.get("tokens", {})
        total = (
            tokens.get("total_tokens")
            if event["action"] == "model_call"
            else event.get("total_tokens")
        )
        reported = bool(event.get("usage_reported")) and type(total) is int and total >= 0
        with self._lock:
            self._completed.append(
                {"kind": event["action"], "reported": reported, "total": total if reported else 0}
            )
        if self.metrics is not None:
            self.metrics.provider(event, total if reported else None)
        if ticket is not None:
            try:
                self.ledger.settle(ticket, total if reported else None)
            except UsageRejected as exc:
                raise BudgetExceeded(exc.code, exc.retry_after) from exc

    def snapshot(self):
        with self._lock:
            return {
                "timeout_seconds": self.timeout_seconds,
                "max_provider_calls": self.max_calls,
                "reserved_provider_calls": self._reserved,
                "remaining_ms": round(self.remaining() * 1000, 2),
                "unknown_usage_calls": self._reserved
                - sum(call["reported"] for call in self._completed),
                "reported_chat_tokens": sum(
                    call["total"]
                    for call in self._completed
                    if call["reported"] and call["kind"] == "model_call"
                ),
                "reported_embedding_tokens": sum(
                    call["total"]
                    for call in self._completed
                    if call["reported"] and call["kind"] == "embedding_call"
                ),
            }


@contextmanager
def budget_scope(budget):
    token = _CURRENT.set(budget)
    try:
        yield budget
    finally:
        _CURRENT.reset(token)


def current_budget():
    return _CURRENT.get()


def reserve_provider_call(trace, stage, payload):
    # Provider calls also occur outside the query HTTP handler in evaluation tools.
    from sffwiki_rag.visibility import current_view

    view = current_view()
    if view is not None:
        view.check()
    budget = current_budget()
    ticket = None
    if budget is not None:
        try:
            ticket = budget.reserve_call(payload)
        except BudgetExceeded as exc:
            if trace is not None:
                trace.append({"action": "budget_rejected", "stage": stage, "reason": exc.code})
            raise
    return budget, ticket
