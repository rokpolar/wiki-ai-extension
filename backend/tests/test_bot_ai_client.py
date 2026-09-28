"""봇 llm_profile OpenRouter 폴백 테스트."""

from unittest.mock import MagicMock

from app.ai.openrouter import call_openrouter, resolve_models


def test_resolve_models_bot_profile():
    from app.core.config import settings

    primary, fallback, any_err = resolve_models("bot")
    assert primary == settings.BOT_AI_MODEL.strip()
    assert fallback == settings.BOT_AI_MODEL_FALLBACK.strip()
    assert any_err is True


def test_call_openrouter_bot_falls_back_on_non_429(monkeypatch):
    monkeypatch.setattr("app.ai.openrouter.settings.BOT_AI_MODEL", "nvidia/bot-primary")
    monkeypatch.setattr("app.ai.openrouter.settings.BOT_AI_MODEL_FALLBACK", "google/bot-fallback")
    monkeypatch.setattr("app.ai.openrouter.settings.OPENROUTER_API_KEY", "test-key")

    calls: list[str] = []

    def fake_post(model):
        calls.append(model)
        response = MagicMock()
        response.ok = model == "google/bot-fallback"
        response.status_code = 200 if response.ok else 500
        response.text = '{"choices":[{"message":{"content":"{}"}}]}'
        response.json.return_value = {"choices": [{"message": {"content": "{}"}}]}
        response.headers = {}
        return response

    monkeypatch.setattr(
        "app.ai.openrouter.requests.post", lambda *a, **k: fake_post(k["json"]["model"])
    )
    monkeypatch.setattr("app.ai.openrouter._record_openrouter_response", lambda *a, **k: None)

    result = call_openrouter([{"role": "user", "content": "hi"}], llm_profile="bot")
    assert result == "{}"
    assert calls == ["nvidia/bot-primary", "google/bot-fallback"]
