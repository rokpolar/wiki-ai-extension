from unittest.mock import MagicMock

import pytest

from app.storage.usage import get_dashboard_stats, record_openrouter_call


@pytest.fixture
def mock_redis(monkeypatch):
    store: dict[str, dict | str | set] = {}
    zsets: dict[str, dict[str, float]] = {}
    ttls: dict[str, int] = {}

    client = MagicMock()

    def hincrby(key, field, amount):
        bucket = store.setdefault(key, {})
        bucket[field] = int(bucket.get(field, 0)) + amount
        return bucket[field]

    def hgetall(key):
        raw = store.get(key, {})
        return {k: str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}

    def expire(key, ttl):
        ttls[key] = ttl

    def zadd(key, mapping):
        zsets.setdefault(key, {}).update(mapping)

    def smembers(key):
        val = store.get(key, set())
        return val if isinstance(val, set) else set()

    def sadd(key, member):
        store.setdefault(key, set()).add(member)

    client.pipeline.return_value = client
    client.hincrby.side_effect = hincrby
    client.hgetall.side_effect = hgetall
    client.expire.side_effect = expire
    client.zadd.side_effect = zadd
    client.execute.return_value = None
    client.smembers.side_effect = smembers
    client.sadd.side_effect = sadd

    monkeypatch.setattr("app.storage.usage._redis", lambda: client)
    monkeypatch.setattr("app.storage.admin_logs.append_admin_log", lambda *a, **k: "log-id")
    return client, store, zsets, ttls


def test_record_openrouter_call_increments_daily_stats(mock_redis):
    """OpenRouter 호출이 일별·모델별 카운트를 올리는지 검증한다."""
    _client, store, _zsets, ttls = mock_redis

    record_openrouter_call("google/gemma-4-31b-it:free", ok=True, task_id="t1")
    record_openrouter_call("google/gemma-4-31b-it:free", ok=False, rate_limited=True)

    day_keys = [k for k in store if k.startswith("ai_extension:stats:calls:")]
    assert len(day_keys) == 1
    calls = store[day_keys[0]]
    assert calls["total"] == 2
    assert calls["success"] == 1
    assert calls["error"] == 1
    assert calls["rate_limit"] == 1
    assert ttls[day_keys[0]] == 90 * 24 * 3600


def test_get_dashboard_stats_returns_daily_series(mock_redis):
    """대시보드 통계 API용 일별 시계열을 반환하는지 검증한다."""
    record_openrouter_call("model/a", ok=True)
    stats = get_dashboard_stats(days=7)
    assert "today" in stats
    assert len(stats["daily"]) == 7
    assert stats["today"]["calls"] >= 1
    assert stats["daily"][-1]["by_model"].get("model/a") == 1


def test_get_models_for_task(mock_redis):
    """작업별 사용 모델 목록을 조회하는지 검증한다."""
    from app.storage.usage import get_models_for_task

    record_openrouter_call("model/a", ok=True, task_id="task-99")
    record_openrouter_call("model/b", ok=True, task_id="task-99")
    assert get_models_for_task("task-99") == ["model/a", "model/b"]
