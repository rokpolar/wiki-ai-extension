"""Shared epoch and UTC ISO timestamps."""

import time
from datetime import UTC, datetime


def now():
    return time.time()


def utc_iso(*, timespec="auto"):
    return datetime.now(UTC).isoformat(timespec=timespec)
