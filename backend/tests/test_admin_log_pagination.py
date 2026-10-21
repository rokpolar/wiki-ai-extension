import json

from app.core import keys
from app.storage import admin_logs


def seed_logs(client, now, count):
    pipe = client.pipeline()
    for index in range(count):
        record = {
            "id": str(index),
            "ts_unix": now - index,
            "level": "error" if index >= count - 10 else "info",
        }
        pipe.zadd(keys.ADMIN_LOGS_INDEX, {str(index): now - index})
        pipe.set(keys.admin_log(str(index)), json.dumps(record))
    pipe.execute()


def test_full_total_and_old_filtered_records_use_batched_reads(fake_redis, monkeypatch):
    now = 2000000000
    monkeypatch.setattr(admin_logs.time, "time", lambda: now)
    seed_logs(fake_redis, now, 6200)
    calls = []
    mget = fake_redis.mget

    def batch(items):
        calls.append(len(items))
        return mget(items)

    monkeypatch.setattr(fake_redis, "mget", batch)
    monkeypatch.setattr(
        fake_redis, "get", lambda *args: (_ for _ in ()).throw(AssertionError("individual GET"))
    )
    page, total = admin_logs.list_admin_logs(limit=100)
    assert total == 6200 and len(page) == 100
    assert len(calls) == 13 and max(calls) <= 500
    filtered, total = admin_logs.list_admin_logs(level="error", limit=5, offset=5)
    assert total == 10 and [item["id"] for item in filtered] == [str(i) for i in range(6195, 6200)]


def test_time_range_missing_corrupt_and_expired_index_entries(fake_redis, monkeypatch):
    now = 2000000000
    monkeypatch.setattr(admin_logs.time, "time", lambda: now)
    seed_logs(fake_redis, now, 100)
    fake_redis.delete(keys.admin_log("10"))
    fake_redis.set(keys.admin_log("11"), "broken json")
    fake_redis.set(keys.admin_log("12"), "[]")
    fake_redis.zadd(keys.ADMIN_LOGS_INDEX, {"expired": now - admin_logs._retention_sec() - 1})
    page, total = admin_logs.list_admin_logs(from_ts=now - 20, to_ts=now - 10)
    assert total == len(page) == 8
    assert {item["id"] for item in page} == {str(i) for i in range(13, 21)}
    assert all(
        fake_redis.zscore(keys.ADMIN_LOGS_INDEX, item) is None
        for item in ("expired", "10", "11", "12")
    )


def test_appending_logs_prunes_retention_index_without_a_dashboard_read(fake_redis, monkeypatch):
    now = 2000000000
    monkeypatch.setattr(admin_logs.time, "time", lambda: now)
    fake_redis.zadd(keys.ADMIN_LOGS_INDEX, {"expired": now - admin_logs._retention_sec() - 1})
    log_id = admin_logs.append_admin_log("new")
    assert fake_redis.zrange(keys.ADMIN_LOGS_INDEX, 0, -1) == [log_id]
