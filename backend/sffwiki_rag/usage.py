"""Cross-process provider admission and usage accounting for the HTTP service."""

import json
import math
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

APP_ID = 0x53465531
MAX_COUNTER = 10**12


class UsageRejected(Exception):
    def __init__(self, code, retry_after=None):
        self.code = code
        self.retry_after = retry_after
        super().__init__(code)


def token_reservation(payload):
    """Documented conservative estimate, independent of prices and tokenizer APIs."""
    output = payload.get("max_completion_tokens", payload.get("max_tokens", 0))
    if type(output) is not int or not 0 <= output <= MAX_COUNTER:
        raise ValueError("invalid provider output limit")
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + output + 256


def periods(now):
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    next_day = day + timedelta(days=1)
    next_month = (month + timedelta(days=32)).replace(day=1)
    return (
        ("day", day.date().isoformat(), max(1, math.ceil((next_day - now).total_seconds()))),
        ("month", month.strftime("%Y-%m"), max(1, math.ceil((next_month - now).total_seconds()))),
    )


class UsageLedger:
    def __init__(self, path, daily_calls, monthly_tokens, *, clock=None, initialize=True):
        for limit in (daily_calls, monthly_tokens):
            if limit is not None and (type(limit) is not int or not 1 <= limit <= MAX_COUNTER):
                raise ValueError("provider usage limits must be positive integers")
        self.path = Path(path).resolve()
        self.daily_calls = daily_calls
        self.monthly_tokens = monthly_tokens
        self.clock = clock or (lambda: datetime.now(UTC))
        if not initialize:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self.write() as db:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            if app_id == APP_ID:
                if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                    raise ValueError("unsupported provider usage database")
                return
            if app_id or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise ValueError("provider usage path is not an empty database")
            db.execute("""
                CREATE TABLE totals (
                    period TEXT NOT NULL, boundary TEXT NOT NULL,
                    calls INTEGER NOT NULL DEFAULT 0,
                    accounted_tokens INTEGER NOT NULL DEFAULT 0,
                    reported_tokens INTEGER NOT NULL DEFAULT 0,
                    settled INTEGER NOT NULL DEFAULT 0,
                    unknown INTEGER NOT NULL DEFAULT 0,
                    estimate_overruns INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(period,boundary)
                )
                """)
            db.execute("""
                CREATE TABLE calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, month TEXT NOT NULL,
                    estimate INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending'
                )
                """)
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute("PRAGMA user_version=1")

    @classmethod
    def from_env(cls, *, initialize=True):
        path = os.getenv("RAG_USAGE_DB")
        daily = os.getenv("RAG_DAILY_PROVIDER_CALLS")
        monthly = os.getenv("RAG_MONTHLY_PROVIDER_TOKENS")
        if not path:
            if daily or monthly:
                raise ValueError("provider usage limits require RAG_USAGE_DB")
            return None
        return cls(
            path,
            int(daily) if daily else None,
            int(monthly) if monthly else None,
            initialize=initialize,
        )

    @contextmanager
    def write(self):
        try:
            with closing(
                sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=0.4)
            ) as db:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    yield db
        except (sqlite3.Error, OSError) as exc:
            raise UsageRejected("provider_usage_unavailable") from exc

    def reserve(self, estimate, check=None):
        if type(estimate) is not int or not 1 <= estimate <= MAX_COUNTER:
            raise ValueError("invalid provider token reservation")
        with self.write() as db:
            if check:
                check()
            day, month = periods(self.clock())
            for period, boundary, _ in (day, month):
                db.execute(
                    "INSERT OR IGNORE INTO totals(period,boundary) VALUES(?,?)", (period, boundary)
                )
            calls = db.execute(
                "SELECT calls FROM totals WHERE period=? AND boundary=?", day[:2]
            ).fetchone()[0]
            used = db.execute(
                "SELECT accounted_tokens FROM totals WHERE period=? AND boundary=?", month[:2]
            ).fetchone()[0]
            if self.monthly_tokens is not None and estimate > self.monthly_tokens:
                raise UsageRejected("provider_request_exceeds_monthly_budget")
            limits = []
            if self.daily_calls is not None and calls >= self.daily_calls:
                limits.append((day[2], "provider_daily_calls_exhausted"))
            if self.monthly_tokens is not None and used + estimate > self.monthly_tokens:
                limits.append((month[2], "provider_monthly_tokens_exhausted"))
            if limits:
                wait, code = max(limits)
                raise UsageRejected(code, wait)
            for period, boundary, _ in (day, month):
                db.execute(
                    """UPDATE totals SET calls=calls+1,accounted_tokens=accounted_tokens+?
                       WHERE period=? AND boundary=?""",
                    (estimate, period, boundary),
                )
            return db.execute(
                "INSERT INTO calls(day,month,estimate) VALUES(?,?,?)", (day[1], month[1], estimate)
            ).lastrowid

    def settle(self, ticket, reported):
        if type(reported) is not int or not 0 <= reported <= MAX_COUNTER:
            reported = None
        with self.write() as db:
            row = db.execute(
                "SELECT day,month,estimate FROM calls WHERE id=? AND state='pending'", (ticket,)
            ).fetchone()
            if row is None:
                return
            day, month, estimate = row
            db.execute(
                "UPDATE calls SET state=? WHERE id=?",
                ("unknown" if reported is None else "reported", ticket),
            )
            for period, boundary in (("day", day), ("month", month)):
                db.execute(
                    """UPDATE totals
                       SET accounted_tokens=accounted_tokens+?,reported_tokens=reported_tokens+?,
                           settled=settled+1,unknown=unknown+?,estimate_overruns=estimate_overruns+?
                       WHERE period=? AND boundary=?""",
                    (
                        0 if reported is None else reported - estimate,
                        reported or 0,
                        int(reported is None),
                        int(reported is not None and reported > estimate),
                        period,
                        boundary,
                    ),
                )

    def summary(self):
        try:
            with (
                closing(
                    sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0.4)
                ) as db,
                db,
            ):
                db.execute("BEGIN")
                if db.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
                    raise UsageRejected("provider_usage_unavailable")
                result = {}
                for period, boundary, reset_after in periods(self.clock()):
                    row = db.execute(
                        """SELECT calls,accounted_tokens,reported_tokens,settled,unknown,estimate_overruns
                           FROM totals WHERE period=? AND boundary=?""",
                        (period, boundary),
                    ).fetchone() or (0, 0, 0, 0, 0, 0)
                    calls, accounted, reported, settled, unknown, overruns = row
                    result[period] = {
                        "utc": boundary,
                        "reset_after_seconds": reset_after,
                        "reserved_calls": calls,
                        "accounted_tokens": accounted,
                        "reported_tokens": reported,
                        "unknown_calls": unknown,
                        "unsettled_calls": calls - settled,
                        "estimate_overruns": overruns,
                    }
                result["limits"] = {
                    "daily_calls": self.daily_calls,
                    "monthly_tokens": self.monthly_tokens,
                }
                return result
        except (sqlite3.Error, OSError) as exc:
            raise UsageRejected("provider_usage_unavailable") from exc


def main():
    ledger = UsageLedger.from_env(initialize=False)
    if ledger is None:
        raise SystemExit("RAG_USAGE_DB is not configured")
    print(json.dumps(ledger.summary(), indent=2))


if __name__ == "__main__":
    main()
