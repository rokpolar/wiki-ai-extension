"""서킷 브레이커·대량 모드 테스트."""

from app.bot.circuit import is_bulk_mode, is_fetch_circuit_open, record_fetch_failure, set_bulk_mode


def test_fetch_circuit_opens_after_threshold(monkeypatch):
    monkeypatch.setattr("app.bot.circuit.settings.BOT_CIRCUIT_FETCH_THRESHOLD", 3)
    monkeypatch.setattr("app.bot.circuit.settings.BOT_CIRCUIT_OPEN_SEC", 60)
    assert not is_fetch_circuit_open()
    for _ in range(3):
        record_fetch_failure()
    assert is_fetch_circuit_open()


def test_bulk_mode_toggle():
    assert not is_bulk_mode()
    set_bulk_mode(True)
    assert is_bulk_mode()
    set_bulk_mode(False)
    assert not is_bulk_mode()
