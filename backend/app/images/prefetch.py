"""Run independent image downloads a few at a time while their results are used in order."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from itertools import islice
from typing import TypeVar

MAX_DOWNLOADS = 3

T = TypeVar("T")
R = TypeVar("R")


def prefetch(items: Iterable[T], load: Callable[[T], R]) -> Iterator[R | Exception]:
    """Yield load(item) for each item in input order; a failed load yields its exception.

    At most MAX_DOWNLOADS results are being loaded or waiting to be used, so a long batch
    never holds every image in memory.
    """
    rest = iter(items)
    pool = ThreadPoolExecutor(max_workers=MAX_DOWNLOADS)
    try:
        queue: deque[Future[R]] = deque(
            pool.submit(load, item) for item in islice(rest, MAX_DOWNLOADS)
        )
        while queue:
            future = queue.popleft()
            outcome: R | Exception
            try:
                outcome = future.result()
            except Exception as exc:  # noqa: BLE001 - the caller reports each item separately
                outcome = exc
            yield outcome
            del future, outcome
            queue.extend(pool.submit(load, item) for item in islice(rest, 1))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
