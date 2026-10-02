from app.content.wikitext import (
    fill_empty_infobox_params,
    generate_wikitext,
    outline_sections,
    set_infobox_params,
    strip_markdown_artifacts,
)


def test_generate_wikitext_basic():
    """템플릿 필드로 기본 위키텍스트를 생성하는지 검증한다."""
    result = generate_wikitext("인물정보", {"이름": "홍길동", "직업": "의적"})
    assert "{{인물정보" in result
    assert "|이름=홍길동" in result
    assert "|직업=의적" in result
    assert result.endswith("}}")


def test_generate_wikitext_empty_fields():
    """빈 필드일 때도 올바른 템플릿 구조를 생성하는지 검증한다."""
    result = generate_wikitext("빈틀", {})
    lines = result.split("\n")
    assert lines[0] == "{{빈틀"
    assert lines[-1] == "}}"


def test_generate_wikitext_appends_body_below_template():
    """템플릿 아래에 본문 위키텍스트를 붙이는지 검증한다."""
    result = generate_wikitext(
        "제품정보",
        {"이름": "테스트 제품"},
        "== 개요 ==\n사진과 설명을 종합한 본문입니다.",
    )

    assert result.startswith("{{제품정보\n|이름=테스트 제품\n}}")
    assert "\n\n== 개요 ==\n사진과 설명을 종합한 본문입니다." in result


def test_generate_wikitext_skips_empty_field_values():
    """빈 문자열/공백 필드 값은 템플릿에 포함하지 않는지 검증한다."""
    result = generate_wikitext("틀", {"있음": "값", "없음": "", "공백": "   "})
    assert "|있음=값" in result
    assert "없음" not in result
    assert "공백" not in result


def test_generate_wikitext_wraps_body_without_section():
    """섹션 헤더가 없는 본문은 '개요'로 감싸는지 검증한다."""
    result = generate_wikitext("틀", {}, "그냥 문장만 있는 본문")
    assert "== 개요 ==\n그냥 문장만 있는 본문" in result


def test_generate_wikitext_does_not_add_empty_section():
    """섹션이 하나뿐이어도 빈 두 번째 섹션을 덧붙이지 않는지 검증한다."""
    result = generate_wikitext("틀", {}, "== 개요 ==\n내용")
    assert "== 설명 ==" not in result
    assert result.count("==") == 2


def test_strip_markdown_bold_to_wiki():
    """마크다운 굵게 **x**를 위키 '''x'''로 바꾸는지 검증한다."""
    assert strip_markdown_artifacts("이것은 **중요**합니다") == "이것은 '''중요'''합니다"


def test_strip_markdown_heading_to_wiki():
    """마크다운 헤딩 ##/###를 위키 ==/===로 바꾸는지 검증한다."""
    assert strip_markdown_artifacts("## 개요") == "== 개요 =="
    assert strip_markdown_artifacts("### 세부") == "=== 세부 ==="


def test_strip_markdown_bullet_and_link():
    """마크다운 불릿(-)과 링크를 위키 문법으로 바꾸는지 검증한다."""
    assert strip_markdown_artifacts("- 항목") == "* 항목"
    assert (
        strip_markdown_artifacts("[디시](https://gall.dcinside.com/x)")
        == "[https://gall.dcinside.com/x 디시]"
    )


def test_strip_markdown_keeps_single_hash():
    """단일 #(위키 번호 목록)은 헤딩으로 바꾸지 않는지 검증한다."""
    assert strip_markdown_artifacts("# 첫번째") == "# 첫번째"


def test_generate_wikitext_sanitizes_markdown_in_body_and_fields():
    """본문·필드 값의 마크다운이 위키 문법으로 정리되는지 검증한다."""
    result = generate_wikitext("틀", {"이름": "**ASUS**"}, "## 사양\n- 32GB")
    assert "|이름='''ASUS'''" in result
    assert "== 사양 ==" in result
    assert "* 32GB" in result
    assert "**" not in result


def test_set_infobox_params_overwrites_existing_values():
    source = "{{GPU\n|이름=옛이름\n|TDP=200W\n}}\n\n== 개요 ==\n본문"
    updated, changed = set_infobox_params(
        source, "GPU", {"이름": "새이름", "TDP": "250W"}, overwrite=True
    )
    assert "|이름=새이름" in updated
    assert "|TDP=250W" in updated
    assert set(changed) == {"이름", "TDP"}


def test_outline_sections_keeps_lead_and_headings():
    source = "{{정보|이름=제품}}\n\n도입 문장\n\n== 사양 ==\n전원 120W\n\n== 갤러리 ==\n<gallery></gallery>"
    sections = outline_sections(source)
    assert [item["heading"] for item in sections] == ["", "사양", "갤러리"]
    assert sections[1]["level"] == 2
    assert "전원 120W" in sections[1]["preview"]
    assert "도입 문장" in sections[0]["preview"]


def test_fill_empty_infobox_params_preserves_existing_values():
    source = "{{GPU\n|이름=유지\n|TDP=\n}}\n\n== 개요 ==\n본문"
    updated, changed = fill_empty_infobox_params(source, "GPU", {"이름": "바꿈", "TDP": "300W"})
    assert "|이름=유지" in updated
    assert "|TDP=300W" in updated
    assert changed == ["TDP"]
