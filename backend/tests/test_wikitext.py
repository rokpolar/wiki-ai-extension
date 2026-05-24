from wikitext import generate_wikitext


def test_generate_wikitext_basic():
    result = generate_wikitext("인물정보", {"이름": "홍길동", "직업": "의적"})
    assert "{{인물정보" in result
    assert "|이름=홍길동" in result
    assert "|직업=의적" in result
    assert result.endswith("}}")


def test_generate_wikitext_empty_fields():
    result = generate_wikitext("빈틀", {})
    lines = result.split("\n")
    assert lines[0] == "{{빈틀"
    assert lines[-1] == "}}"
