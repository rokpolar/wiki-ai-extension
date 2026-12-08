"""Reusable asynchronous HTTP transport for synchronous, budgeted query workers."""

import asyncio
import threading
from concurrent.futures import CancelledError
from concurrent.futures import TimeoutError as FutureTimeout

import httpx
import requests

from sffwiki_rag.budget import BudgetExceeded


class ProviderResponse:
    def __init__(self, response):
        self._response = response
        self.status_code = response.status_code

    def json(self):
        return self._response.json()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("provider_http_error", response=self)


class BudgetTransport:
    def __init__(self, concurrency, client_factory=None):
        self._client_factory = client_factory or (
            lambda: httpx.AsyncClient(
                timeout=httpx.Timeout(25, connect=3, pool=3),
                limits=httpx.Limits(
                    max_connections=concurrency, max_keepalive_connections=concurrency
                ),
                follow_redirects=False,
            )
        )
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._thread = None
        self._loop = None
        self._client = None
        self._closed = False
        self._startup_failed = False

    def _run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            self._client = self._client_factory()
            with self._lock:
                self._loop = loop
                if self._closed:
                    loop.call_soon(loop.stop)
            self._ready.set()
            loop.run_forever()
        except Exception:
            self._startup_failed = True
            self._ready.set()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            if self._client is not None:
                loop.run_until_complete(self._client.aclose())
            loop.close()

    def _start(self, budget):
        with self._lock:
            if self._closed:
                raise BudgetExceeded("service_stopping")
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="rag-provider", daemon=True)
                self._thread.start()
        if not self._ready.wait(timeout=min(3, budget.remaining())):
            budget.check()
            raise requests.Timeout("provider_transport_start_timeout")
        if self._startup_failed:
            raise requests.ConnectionError("provider_transport_start_failed")
        return self._loop

    async def _send(self, endpoint, payload, headers, budget):
        budget.check()
        try:
            # The budget's concurrent future owns the whole-body deadline.
            # A second asyncio deadline can interrupt HTTPX cancellation cleanup.
            return await self._client.post(endpoint, json=payload, headers=headers)
        except TimeoutError:
            budget.check()
            raise requests.Timeout("provider_call_timeout") from None
        except httpx.TimeoutException:
            budget.check()
            raise requests.Timeout("provider_socket_timeout") from None
        except (httpx.HTTPError, httpx.InvalidURL):
            raise requests.ConnectionError("provider_request_failed") from None

    def post(self, endpoint, payload, headers, budget):
        budget.check()
        loop = self._start(budget)
        coroutine = self._send(endpoint, payload, headers, budget)
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, loop)
        except RuntimeError:
            coroutine.close()
            raise BudgetExceeded("service_stopping") from None
        budget.attach(future)
        try:
            return ProviderResponse(future.result(timeout=budget.remaining()))
        except FutureTimeout:
            budget.cancel("query_deadline_exceeded")
            raise BudgetExceeded("query_deadline_exceeded") from None
        except CancelledError:
            budget.check()
            raise BudgetExceeded("query_cancelled") from None
        finally:
            budget.detach(future)

    def close(self):
        with self._lock:
            self._closed = True
            loop, thread = self._loop, self._thread
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if thread is not None:
            thread.join(timeout=2)


def post_json(endpoint, payload, headers, budget):
    if budget is None:
        return requests.post(
            endpoint, json=payload, headers=headers, timeout=(3, 25), allow_redirects=False
        )
    return budget.transport.post(endpoint, payload, headers, budget)
