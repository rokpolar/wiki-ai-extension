"""시스템 프롬프트 문구 테스트."""

from app.ai.prompts import build_append_prompt, build_dc_wiki_prompt, build_extract_fields_prompt


def test_dc_prompt_uses_analysis_only_images_and_allows_stub():
    """디시 프롬프트가 파일 링크를 금지하고 짧은 글 stub를 허용하는지 검증한다."""
    prompt = build_dc_wiki_prompt()
    assert "[[파일:" in prompt and "넣지 않는다" in prompt
    assert "제목이 가장 중요한 단서" in prompt
    assert "짧은 개요 한 단락" in prompt
    assert "원문 URL은 각주로 연결" in prompt
    assert "[IMAGE:n]" not in prompt


def test_dc_prompt_subject_mode_writes_about_subject():
    """강제 제목이 주어지면 게시글 요약이 아니라 주제 설명 문서를 쓰도록 지시하는지 검증한다."""
    subject = "ASUS PROART 지포스 RTX5090 OC D7 32GB"
    prompt = build_dc_wiki_prompt(template_name="GPU", subject_title=subject)
    assert subject in prompt
    assert f"'{subject}' 자체를 설명하는" in prompt
    assert f'"title": "{subject}"' in prompt
    assert "[[파일:" in prompt and "넣지 않는다" in prompt


def test_dc_prompt_without_template_omits_fields_key():
    """틀이 없으면 출력 형식에 fields 키를 요구하지 않는지 검증한다."""
    prompt = build_dc_wiki_prompt()
    assert '"fields"' not in prompt
    assert "[틀 필드]" not in prompt


def test_extract_fields_prompt_mentions_image_rule_only_with_images():
    """사진이 있을 때만 사진 참고 규칙이 붙는지 검증한다."""
    with_images = build_extract_fields_prompt("GPU", None, has_images=True)
    without_images = build_extract_fields_prompt("GPU", None, has_images=False)

    assert "사진은 내용 파악용 참고 자료다" in with_images
    assert "사진은 내용 파악용 참고 자료다" not in without_images


def test_append_prompt_adds_infobox_block_with_templatedata():
    """TemplateData가 있으면 인포박스 편집 안내 블록이 붙는지 검증한다."""
    templatedata = {"params": {"이름": {"label": "이름"}}, "param_order": ["이름"]}

    with_infobox = build_append_prompt("GPU", templatedata)
    without_infobox = build_append_prompt(None, None)

    assert "[인포박스]" in with_infobox
    assert "[인포박스]" not in without_infobox


def test_append_prompt_notes_instruction_only_mode():
    """지시사항만 있을 때 그에 맞는 안내가 붙는지 검증한다."""
    prompt = build_append_prompt(instruction_only=True)
    assert "지시사항과 기존 문서만으로 작업한다" in prompt
