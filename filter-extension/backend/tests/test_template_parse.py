from template_parse import parse_template_fields

CASE_WT = """
어떤 케이스 설명.
{{Case
| 사진 = MyCase.jpg
| 사이즈 = 387 x 230 x 96
| 부피 = 8.5 L
| 메인보드 호환 = ITX, mATX
}}
본문 내용.
"""

ALIAS_WT = "{{태블릿PC|이름=Tab|화면 크기=11}}"

BROKEN_WT = "{{|이상한}} 그리고 {{Case|부피=10L}}"


def test_parse_matches_template():
    fields = parse_template_fields(CASE_WT, {"Case"})
    assert fields["부피"] == "8.5 L"
    assert fields["사이즈"] == "387 x 230 x 96"
    assert fields["메인보드 호환"] == "ITX, mATX"


def test_parse_no_match():
    assert parse_template_fields(CASE_WT, {"GPU"}) is None


def test_parse_alias_name():
    fields = parse_template_fields(ALIAS_WT, {"TabletPC", "태블릿PC"})
    assert fields["화면 크기"] == "11"


def test_parse_survives_broken_templates():
    fields = parse_template_fields(BROKEN_WT, {"Case"})
    assert fields == {"부피": "10L"}


def test_parse_empty():
    assert parse_template_fields("", {"Case"}) is None
