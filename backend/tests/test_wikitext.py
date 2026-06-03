from wikitext import generate_wikitext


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
