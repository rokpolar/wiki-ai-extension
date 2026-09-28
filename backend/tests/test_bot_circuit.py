"""서킷 브레이커 테스트."""

from unittest.mock import patch

import fakeredis

from app.bot.circuit import is_fetch_circuit_open, record_fetch_failure


@patch("app.bot.circuit._redis")
@patch("app.bot.circuit.settings.BOT_CIRCUIT_FETCH_THRESHOLD", 3)
@patch("app.bot.circuit.settings.BOT_CIRCUIT_WINDOW_SEC", 600)
@patch("app.bot.circuit.settings.BOT_CIRCUIT_OPEN_SEC", 60)
def test_fetch_circuit_opens_after_threshold(mock_redis_fn):
    client = fakeredis.FakeRedis(decode_responses=True)
    mock_redis_fn.return_value = client

    assert not is_fetch_circuit_open()
    for _ in range(3):
        record_fetch_failure()
    assert is_fetch_circuit_open()
