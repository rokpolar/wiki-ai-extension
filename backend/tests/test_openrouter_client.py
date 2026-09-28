"""OpenRouter 전송 계층 테스트 — JSON 파싱, 모델 전환, 사용량 기록."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests

from app.ai.openrouter import (
    MODEL_SWITCH_USER_MESSAGE,
    build_image_content,
    build_messages,
    call_openrouter,
    extract_openrouter_content,
    parse_json_response,
)

PRIMARY_MODEL = "google/gemma-4-31b-it:free"
FALLBACK_MODEL = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"

RATE_LIMIT_BODY = '{"error":{"message":"rate-limited upstream"}}'
OK_BODY = '{"choices":[{"message":{"content":"{\\"title\\":\\"ok\\"}"}}]}'
FALLBACK_OK_BODY = '{"choices":[{"message":{"content":"{\\"title\\":\\"fallback\\"}"}}]}'


def _mock_response(status_code: int, body: str = "") -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = body.encode()
    return response


@pytest.fixture
def default_models(monkeypatch):
    """기본 프로필의 primary/fallback 모델을 테스트 값으로 고정한다."""
    monkeypatch.setattr("app.ai.openrouter.settings.AI_MODEL", PRIMARY_MODEL)
    monkeypatch.setattr("app.ai.openrouter.settings.AI_MODEL_FALLBACK", FALLBACK_MODEL)
    monkeypatch.setattr("app.ai.openrouter.time.sleep", lambda _sec: None)


def test_parse_json_response_plain():
    """순수 JSON 문자열을 파싱하는지 검증한다."""
    data = parse_json_response('{"title": "테스트", "fields": {"a": "1"}}')
    assert data["title"] == "테스트"


def test_parse_json_response_markdown_block():
    """마크다운 코드 블록 안의 JSON을 파싱하는지 검증한다."""
    data = parse_json_response('```json\n{"title": "x", "fields": {}}\n```')
    assert data["title"] == "x"


def test_parse_json_response_invalid_raises():
    """잘못된 JSON은 JSONDecodeError를 발생시키는지 검증한다."""
    with pytest.raises(json.JSONDecodeError):
        parse_json_response("not json")


def test_parse_json_response_extracts_object_from_prose():
    """약한 모델이 JSON 앞뒤에 설명을 붙여도 본체를 추출하는지 검증한다."""
    raw = '네, 알겠습니다:\n{"title": "x", "body_wikitext": "== 개요 =="}\n위 내용입니다.'
    data = parse_json_response(raw)
    assert data["title"] == "x"
    assert data["body_wikitext"] == "== 개요 =="


def test_parse_json_response_handles_nested_braces():
    """중첩된 {}가 있어도 첫 객체 전체를 올바르게 추출하는지 검증한다."""
    raw = 'output: {"fields": {"a": "1", "b": "2"}, "title": "t"} done'
    data = parse_json_response(raw)
    assert data["fields"] == {"a": "1", "b": "2"}
    assert data["title"] == "t"


def test_parse_json_response_none_raises():
    """None 응답은 TypeError 대신 명확한 ValueError를 발생시키는지 검증한다."""
    with pytest.raises(ValueError, match="비어 있습니다"):
        parse_json_response(None)


def test_extract_openrouter_content_raises_when_content_missing():
    """HTTP 200이어도 content가 없으면 ValueError를 발생시키는지 검증한다."""
    response = _mock_response(200, '{"choices":[{"message":{"role":"assistant","content":null}}]}')
    with pytest.raises(ValueError, match="content가 비어 있습니다"):
        extract_openrouter_content(response)


def test_extract_openrouter_content_falls_back_to_reasoning():
    """content가 비고 reasoning만 있으면 reasoning을 쓰는지 검증한다."""
    response = _mock_response(
        200, '{"choices":[{"message":{"content":"","reasoning":"생각한 내용"}}]}'
    )
    assert extract_openrouter_content(response) == "생각한 내용"


def test_build_image_content_makes_data_urls():
    """이미지 목록이 data URL 형태의 image_url 항목으로 바뀌는지 검증한다."""
    parts = build_image_content([{"mime": "image/png", "base64": "AAA"}, {"base64": "BBB"}])
    assert parts == [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,BBB"}},
    ]


def test_build_messages_puts_text_before_images():
    """사용자 메시지가 텍스트 다음에 이미지를 담는지 검증한다."""
    messages = build_messages("시스템", "사용자 입력", [{"base64": "AAA"}])

    assert messages[0] == {"role": "system", "content": "시스템"}
    assert messages[1]["content"][0] == {"type": "text", "text": "사용자 입력"}
    assert messages[1]["content"][1]["type"] == "image_url"


def test_call_openrouter_retries_primary_once_on_rate_limit(default_models):
    """기본 모델 429 시 같은 모델로 한 번 더 시도하는지 검증한다."""
    calls: list[str] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        if len(calls) == 1:
            return _mock_response(429, RATE_LIMIT_BODY)
        return _mock_response(200, OK_BODY)

    with (
        patch("app.ai.openrouter.requests.post", side_effect=fake_post),
        patch("app.ai.openrouter.record_openrouter_call"),
    ):
        result = call_openrouter([{"role": "user", "content": "hi"}])

    assert result == '{"title":"ok"}'
    assert calls == [PRIMARY_MODEL, PRIMARY_MODEL]


def test_call_openrouter_switches_to_fallback_after_second_rate_limit(default_models):
    """기본 모델 429가 두 번이면 fallback 모델로 전환하는지 검증한다."""
    calls: list[str] = []
    logged: list[tuple] = []
    progress = SimpleNamespace(
        log=lambda message, level="info", step=None: logged.append((message, step))
    )

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        if json["model"] == PRIMARY_MODEL:
            return _mock_response(429, RATE_LIMIT_BODY)
        return _mock_response(200, FALLBACK_OK_BODY)

    with (
        patch("app.ai.openrouter.requests.post", side_effect=fake_post),
        patch("app.ai.openrouter.record_openrouter_call"),
    ):
        result = call_openrouter([{"role": "user", "content": "hi"}], progress=progress)

    assert result == '{"title":"fallback"}'
    assert calls == [PRIMARY_MODEL, PRIMARY_MODEL, FALLBACK_MODEL]
    assert (MODEL_SWITCH_USER_MESSAGE, "model_switch") in logged


def test_call_openrouter_raises_non_rate_limit_immediately(default_models):
    """429가 아닌 오류는 fallback 없이 즉시 실패하는지 검증한다."""

    def fake_post(url, headers=None, json=None, timeout=None):
        return _mock_response(401, '{"error":"unauthorized"}')

    with (
        patch("app.ai.openrouter.requests.post", side_effect=fake_post),
        patch("app.ai.openrouter.record_openrouter_call"),
    ):
        with pytest.raises(requests.HTTPError) as exc:
            call_openrouter([{"role": "user", "content": "hi"}])

    assert exc.value.response.status_code == 401


def test_call_openrouter_raises_when_fallback_same_as_primary(monkeypatch):
    """fallback이 primary와 같으면 전환하지 않고 429 오류를 올리는지 검증한다."""
    monkeypatch.setattr("app.ai.openrouter.settings.AI_MODEL", PRIMARY_MODEL)
    monkeypatch.setattr("app.ai.openrouter.settings.AI_MODEL_FALLBACK", PRIMARY_MODEL)
    monkeypatch.setattr("app.ai.openrouter.time.sleep", lambda _sec: None)

    calls: list[str] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        return _mock_response(429, RATE_LIMIT_BODY)

    with (
        patch("app.ai.openrouter.requests.post", side_effect=fake_post),
        patch("app.ai.openrouter.record_openrouter_call"),
    ):
        with pytest.raises(requests.HTTPError):
            call_openrouter([{"role": "user", "content": "hi"}])

    assert calls == [PRIMARY_MODEL, PRIMARY_MODEL]


def test_call_openrouter_records_usage(monkeypatch):
    """성공적인 OpenRouter 호출이 usage tracker에 기록되는지 검증한다."""
    monkeypatch.setattr("app.ai.openrouter.settings.AI_MODEL", "test/model")
    recorded: list[tuple] = []
    monkeypatch.setattr(
        "app.ai.openrouter.record_openrouter_call",
        lambda model, **kwargs: recorded.append((model, kwargs)),
    )

    def fake_post(url, headers=None, json=None, timeout=None):
        return _mock_response(
            200,
            '{"choices":[{"message":{"content":"{}"}}],"usage":{"prompt_tokens":10,"completion_tokens":5}}',
        )

    with patch("app.ai.openrouter.requests.post", side_effect=fake_post):
        call_openrouter([{"role": "user", "content": "hi"}])

    assert len(recorded) == 1
    assert recorded[0][0] == "test/model"
    assert recorded[0][1]["ok"] is True
