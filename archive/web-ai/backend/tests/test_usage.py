"""OpenRouter 사용량 통계 테스트."""

from app.core import keys
from app.storage.usage import get_dashboard_stats, get_models_for_task, record_openrouter_call


def test_record_openrouter_call_increments_daily_stats(fake_redis):
    record_openrouter_call("google/gemma", ok=True, task_id="t1")
    record_openrouter_call("google/gemma", ok=False, rate_limited=True)

    day_keys = fake_redis.keys(keys.stats_calls("*"))
    assert len(day_keys) == 1
    calls = fake_redis.hgetall(day_keys[0])
    assert calls == {"total": "2", "success": "1", "error": "1", "rate_limit": "1"}
    assert 0 < fake_redis.ttl(day_keys[0]) <= 90 * 24 * 3600


def test_record_openrouter_call_counts_tokens(fake_redis):
    record_openrouter_call(
        "m", ok=True, response_json={"usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    )
    stats = get_dashboard_stats(days=1)["daily"][-1]
    assert stats["prompt_tokens"] == 10
    assert stats["completion_tokens"] == 5


def test_dashboard_stats_daily_series():
    record_openrouter_call("model/a", ok=True)
    stats = get_dashboard_stats(days=7)
    assert len(stats["daily"]) == 7
    assert stats["today"]["calls"] == 1
    assert stats["daily"][-1]["by_model"] == {"model/a": 1}


def test_models_for_task_only_successful_calls():
    record_openrouter_call("model/b", ok=True, task_id="task-99")
    record_openrouter_call("model/a", ok=True, task_id="task-99")
    record_openrouter_call("model/c", ok=False, task_id="task-99")
    assert get_models_for_task("task-99") == ["model/a", "model/b"]


def test_dashboard_today_uses_utc_like_the_writer(monkeypatch):
    """KST 자정 직후처럼 로컬 날짜가 UTC보다 하루 앞서도 오늘 통계가 0으로 보이지 않아야 한다."""
    import time

    monkeypatch.setenv("TZ", "Asia/Seoul")
    time.tzset()
    try:
        record_openrouter_call("model/a", ok=True)
        stats = get_dashboard_stats(days=1)
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
    assert stats["today"]["calls"] == 1
