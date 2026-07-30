import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests

from ai_client import (
    MODEL_SWITCH_USER_MESSAGE,
    _build_dc_wiki_prompt,
    _call_openrouter,
    _parse_json_response,
    detect_image_mime,
    transform_dc_post_to_wiki,
)


def test_detect_image_mime_from_content_type():
    """Content-Type 헤더로 이미지 MIME을 판별하는지 검증한다."""
    assert detect_image_mime(b"", "image/png") == "image/png"


def test_detect_image_mime_from_bytes():
    """파일 바이트 시그니처로 이미지 MIME을 판별하는지 검증한다."""
    png_header = b"\x89PNG\r\n\x1a\n"
    assert detect_image_mime(png_header) == "image/png"


def test_parse_json_response_plain():
    """순수 JSON 문자열을 파싱하는지 검증한다."""
    data = _parse_json_response('{"title": "테스트", "fields": {"a": "1"}}')
    assert data["title"] == "테스트"


def test_parse_json_response_markdown_block():
    """마크다운 코드 블록 안의 JSON을 파싱하는지 검증한다."""
    raw = '```json\n{"title": "x", "fields": {}}\n```'
    data = _parse_json_response(raw)
    assert data["title"] == "x"


def test_parse_json_response_invalid_raises():
    """잘못된 JSON은 JSONDecodeError를 발생시키는지 검증한다."""
    with pytest.raises(json.JSONDecodeError):
        _parse_json_response("not json")


def test_parse_json_response_extracts_object_from_prose():
    """약한 모델이 JSON 앞뒤에 설명을 붙여도 본체를 추출하는지 검증한다."""
    raw = '네, 알겠습니다:\n{"title": "x", "body_wikitext": "== 개요 =="}\n위 내용입니다.'
    data = _parse_json_response(raw)
    assert data["title"] == "x"
    assert data["body_wikitext"] == "== 개요 =="


def test_parse_json_response_handles_nested_braces():
    """중첩된 {}가 있어도 첫 객체 전체를 올바르게 추출하는지 검증한다."""
    raw = 'output: {"fields": {"a": "1", "b": "2"}, "title": "t"} done'
    data = _parse_json_response(raw)
    assert data["fields"] == {"a": "1", "b": "2"}
    assert data["title"] == "t"


def test_parse_json_response_none_raises():
    """None 응답은 TypeError 대신 명확한 ValueError를 발생시키는지 검증한다."""
    with pytest.raises(ValueError, match="비어 있습니다"):
        _parse_json_response(None)


def _mock_response(status_code: int, body: str = "") -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = body.encode()
    return response


def test_extract_openrouter_content_raises_when_content_missing():
    """HTTP 200이어도 content가 없으면 ValueError를 발생시키는지 검증한다."""
    from ai_client import _extract_openrouter_content

    response = _mock_response(200, '{"choices":[{"message":{"role":"assistant","content":null}}]}')
    with pytest.raises(ValueError, match="content가 비어 있습니다"):
        _extract_openrouter_content(response)


def test_call_openrouter_retries_primary_once_on_rate_limit(monkeypatch):
    """기본 모델 429 시 같은 모델로 한 번 더 시도하는지 검증한다."""
    monkeypatch.setattr("ai_client.settings.AI_MODEL", "google/gemma-4-31b-it:free")
    monkeypatch.setattr(
        "ai_client.settings.AI_MODEL_FALLBACK",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    )
    monkeypatch.setattr("ai_client.time.sleep", lambda _sec: None)

    calls: list[str] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        if len(calls) == 1:
            return _mock_response(429, '{"error":{"message":"rate-limited upstream"}}')
        return _mock_response(
            200,
            '{"choices":[{"message":{"content":"{\\"title\\":\\"ok\\"}"}}]}',
        )

    with patch("ai_client.requests.post", side_effect=fake_post), patch(
        "ai_client.record_openrouter_call"
    ):
        result = _call_openrouter([{"role": "user", "content": "hi"}])

    assert result == '{"title":"ok"}'
    assert calls == ["google/gemma-4-31b-it:free", "google/gemma-4-31b-it:free"]


def test_call_openrouter_switches_to_fallback_after_second_rate_limit(monkeypatch):
    """기본 모델 429가 두 번이면 fallback 모델로 전환하는지 검증한다."""
    monkeypatch.setattr("ai_client.settings.AI_MODEL", "google/gemma-4-31b-it:free")
    monkeypatch.setattr(
        "ai_client.settings.AI_MODEL_FALLBACK",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    )
    monkeypatch.setattr("ai_client.time.sleep", lambda _sec: None)

    calls: list[str] = []
    progress = SimpleNamespace(logged=[])

    def fake_log(message, level="info", step=None):
        progress.logged.append((message, step))

    progress.log = fake_log

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        if json["model"] == "google/gemma-4-31b-it:free":
            return _mock_response(429, '{"error":{"message":"rate-limited upstream"}}')
        return _mock_response(
            200,
            '{"choices":[{"message":{"content":"{\\"title\\":\\"fallback\\"}"}}]}',
        )

    with patch("ai_client.requests.post", side_effect=fake_post), patch(
        "ai_client.record_openrouter_call"
    ):
        result = _call_openrouter([{"role": "user", "content": "hi"}], progress=progress)

    assert result == '{"title":"fallback"}'
    assert calls == [
        "google/gemma-4-31b-it:free",
        "google/gemma-4-31b-it:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    ]
    assert (MODEL_SWITCH_USER_MESSAGE, "model_switch") in progress.logged


def test_call_openrouter_raises_non_rate_limit_immediately(monkeypatch):
    """429가 아닌 오류는 fallback 없이 즉시 실패하는지 검증한다."""
    monkeypatch.setattr("ai_client.settings.AI_MODEL", "google/gemma-4-31b-it:free")
    monkeypatch.setattr(
        "ai_client.settings.AI_MODEL_FALLBACK",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    )

    def fake_post(url, headers=None, json=None, timeout=None):
        return _mock_response(401, '{"error":"unauthorized"}')

    with patch("ai_client.requests.post", side_effect=fake_post), patch(
        "ai_client.record_openrouter_call"
    ):
        with pytest.raises(requests.HTTPError) as exc:
            _call_openrouter([{"role": "user", "content": "hi"}])

    assert exc.value.response.status_code == 401


def test_call_openrouter_records_usage(monkeypatch):
    """성공적인 OpenRouter 호출이 usage tracker에 기록되는지 검증한다."""
    monkeypatch.setattr("ai_client.settings.AI_MODEL", "test/model")
    recorded: list[tuple] = []

    def capture(model, **kwargs):
        recorded.append((model, kwargs))

    monkeypatch.setattr("ai_client.record_openrouter_call", capture)

    def fake_post(url, headers=None, json=None, timeout=None):
        return _mock_response(
            200,
            '{"choices":[{"message":{"content":"{}"}}],"usage":{"prompt_tokens":10,"completion_tokens":5}}',
        )

    with patch("ai_client.requests.post", side_effect=fake_post):
        _call_openrouter([{"role": "user", "content": "hi"}])

    assert len(recorded) == 1
    assert recorded[0][0] == "test/model"
    assert recorded[0][1]["ok"] is True


def test_dc_prompt_uses_analysis_only_images_and_allows_stub():
    """디시 프롬프트가 파일 링크를 금지하고 짧은 글 stub를 허용하는지 검증한다."""
    prompt = _build_dc_wiki_prompt()
    assert "[[파일:" in prompt and "넣지 않는다" in prompt
    assert "제목이 가장 중요한 단서" in prompt
    assert "짧은 개요 한 단락" in prompt
    assert "== 출처 ==" in prompt
    assert "[IMAGE:n]" not in prompt


def _dc_post(**overrides):
    base = dict(
        source_url="https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1657253",
        gallery_id="sff",
        gallery_type="mgallery",
        post_no=1657253,
        title="5090 후로아트 오버시스템 가격 떴네",
        gallery_name="SFF 마이너 갤러리",
        author="슾슾단",
        posted_at="2026.06.22 16:31:22",
        body_text="[IMAGE:0]\n800",
        images=[],
        attachments=["1000021609.jpg"],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_transform_dc_includes_title_and_strips_image_markers(monkeypatch):
    """디시 변환 입력에 제목이 포함되고 [IMAGE:n] 마커가 제거되는지 검증한다."""
    monkeypatch.setattr("ai_client.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key")
    captured = {}

    def fake_call(messages, progress=None):
        captured["messages"] = messages
        return '{"title": "5090 후로아트 오버시스템", "wikitext": "개요", "summary": "s"}'

    monkeypatch.setattr("ai_client._call_openrouter", fake_call)

    transform_dc_post_to_wiki(_dc_post())

    user_text = captured["messages"][1]["content"][0]["text"]
    assert "5090 후로아트 오버시스템 가격 떴네" in user_text
    assert "[IMAGE:0]" not in user_text
    assert "슾슾단" in user_text


def test_dc_prompt_subject_mode_writes_about_subject():
    """강제 제목이 주어지면 게시글 요약이 아니라 주제 설명 문서를 쓰도록 지시하는지 검증한다."""
    subject = "ASUS PROART 지포스 RTX5090 OC D7 32GB"
    prompt = _build_dc_wiki_prompt(template_name="GPU", subject_title=subject)
    assert subject in prompt
    assert "게시글을 요약하지 마라" in prompt
    assert f'"title": "{subject}"' in prompt
    assert "[[파일:" in prompt and "넣지 않는다" in prompt


def test_transform_dc_subject_mode_foregrounds_title(monkeypatch):
    """강제 제목 사용 시 입력이 문서 주제를 앞세우고 시스템 프롬프트가 주제 모드인지 검증한다."""
    monkeypatch.setattr("ai_client.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key")
    captured = {}

    def fake_call(messages, progress=None):
        captured["messages"] = messages
        return '{"title": "X", "fields": {}, "wikitext": "== 사양 ==", "summary": "s"}'

    monkeypatch.setattr("ai_client._call_openrouter", fake_call)

    subject = "ASUS PROART 지포스 RTX5090 OC D7 32GB"
    transform_dc_post_to_wiki(_dc_post(), template_name="GPU", page_title=subject)

    system_text = captured["messages"][0]["content"]
    user_text = captured["messages"][1]["content"][0]["text"]
    assert subject in system_text
    assert "게시글을 요약하지 마라" in system_text
    assert "[문서 주제" in user_text
    assert subject in user_text
