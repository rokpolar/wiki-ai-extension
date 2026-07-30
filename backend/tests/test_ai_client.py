"""작업별 AI 호출 테스트 — 사용자 메시지 조립과 프롬프트 선택."""

from types import SimpleNamespace

from ai_client import transform_dc_post_to_wiki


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


def _capture_messages(monkeypatch, response_json: str) -> dict:
    """OpenRouter 호출을 가로채 전달된 messages를 담아 주는 헬퍼."""
    monkeypatch.setattr("ai_client.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key")
    captured: dict = {}

    def fake_call(messages, progress=None, *, llm_profile="default"):
        captured["messages"] = messages
        captured["llm_profile"] = llm_profile
        return response_json

    monkeypatch.setattr("openrouter_client.call_openrouter", fake_call)
    return captured


def test_transform_dc_includes_title_and_strips_image_markers(monkeypatch):
    """디시 변환 입력에 제목이 포함되고 [IMAGE:n] 마커가 제거되는지 검증한다."""
    captured = _capture_messages(
        monkeypatch,
        '{"title": "5090 후로아트 오버시스템", "wikitext": "개요", "summary": "s"}',
    )

    transform_dc_post_to_wiki(_dc_post())

    user_text = captured["messages"][1]["content"][0]["text"]
    assert "5090 후로아트 오버시스템 가격 떴네" in user_text
    assert "[IMAGE:0]" not in user_text
    assert "슾슾단" in user_text


def test_transform_dc_subject_mode_foregrounds_title(monkeypatch):
    """강제 제목 사용 시 입력이 문서 주제를 앞세우고 시스템 프롬프트가 주제 모드인지 검증한다."""
    captured = _capture_messages(
        monkeypatch,
        '{"title": "X", "fields": {}, "wikitext": "== 사양 ==", "summary": "s"}',
    )

    subject = "ASUS PROART 지포스 RTX5090 OC D7 32GB"
    transform_dc_post_to_wiki(_dc_post(), template_name="GPU", page_title=subject)

    system_text = captured["messages"][0]["content"]
    user_text = captured["messages"][1]["content"][0]["text"]
    assert subject in system_text
    assert "게시글을 요약하지 마라" in system_text
    assert "[문서 주제" in user_text
    assert subject in user_text


def test_transform_dc_notes_missing_body(monkeypatch):
    """본문이 비어 있으면 제목·사진으로 작성하라는 안내가 들어가는지 검증한다."""
    captured = _capture_messages(
        monkeypatch, '{"title": "T", "wikitext": "개요", "summary": "s"}'
    )

    transform_dc_post_to_wiki(_dc_post(body_text=""))

    user_text = captured["messages"][1]["content"][0]["text"]
    assert "본문 텍스트가 거의 없음" in user_text
