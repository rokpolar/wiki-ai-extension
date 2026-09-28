"""봇 OpenRouter 일일 한도 테스트."""

from unittest.mock import patch

import fakeredis

from app.storage.usage import (
    bot_ingest_budget_remaining,
    get_bot_ingest_calls_today,
    record_openrouter_call,
)


@patch("app.storage.admin_logs._redis")
@patch("app.storage.usage._redis")
def test_bot_ingest_calls_tracked_separately(mock_redis_fn, mock_admin_redis):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_redis_fn.return_value = client
    mock_admin_redis.return_value = client

    record_openrouter_call("nvidia/test", ok=True, job_type="bot_ingest")
    record_openrouter_call("google/test", ok=True, job_type="generate")

    bot_calls = get_bot_ingest_calls_today()
    assert bot_calls.get("total") == 1


@patch("app.storage.admin_logs._redis")
@patch("app.storage.usage._redis")
@patch("app.storage.usage.settings.BOT_INGEST_DAILY_CALL_LIMIT", 600)
def test_bot_budget_remaining(mock_redis_fn, mock_admin_redis):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_redis_fn.return_value = client
    mock_admin_redis.return_value = client

    assert bot_ingest_budget_remaining() == 600
    for _ in range(10):
        record_openrouter_call("nvidia/test", ok=True, job_type="bot_ingest")
    assert bot_ingest_budget_remaining() == 590
