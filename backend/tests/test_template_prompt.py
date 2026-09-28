from app.content.template_fields import (
    build_field_prompt_section,
    build_generic_prompt_section,
    build_templatedata_prompt_section,
    filter_ai_fields,
    valid_field_names,
)

SAMPLE_TD = {
    "description": "사건/사례 정보 틀",
    "params": {
        "name": {
            "label": "사례명",
            "description": "사건 또는 사례의 공식 명칭",
            "required": True,
            "suggested": False,
            "type": "string",
            "default": "",
            "aliases": ["title"],
        },
        "date": {
            "label": "일자",
            "description": "발생 일자 (YYYY-MM-DD)",
            "required": False,
            "suggested": True,
            "type": "date",
            "default": "",
            "aliases": [],
        },
    },
    "param_order": ["name", "date"],
}


def test_build_templatedata_prompt_includes_all_params():
    """TemplateData 기반 프롬프트에 모든 파라미터 정보가 포함되는지 검증한다."""
    prompt = build_templatedata_prompt_section("Case", SAMPLE_TD)
    assert "Case" in prompt
    assert "`name`" in prompt
    assert "`date`" in prompt
    assert "필수" in prompt
    assert "권장" in prompt


def test_build_field_prompt_prefers_templatedata():
    """TemplateData가 있으면 필드 프롬프트가 이를 우선 사용하는지 검증한다."""
    prompt = build_field_prompt_section("Case", SAMPLE_TD)
    assert "MediaWiki TemplateData" in prompt
    assert "`name`" in prompt


def test_build_field_prompt_generic_without_templatedata():
    """TemplateData 없을 때 일반 필드 프롬프트를 생성하는지 검증한다."""
    prompt = build_field_prompt_section("인물정보", None)
    assert "TemplateData가 없으므로" in prompt


def test_build_generic_prompt_section():
    """템플릿 이름만으로 일반 프롬프트 섹션을 생성하는지 검증한다."""
    prompt = build_generic_prompt_section("Test")
    assert "Test" in prompt


def test_valid_field_names_includes_aliases():
    """파라미터명과 별칭이 모두 허용 집합에 포함되는지 검증한다."""
    names = valid_field_names(SAMPLE_TD)
    assert names == {"name", "title", "date"}


def test_filter_ai_fields_drops_empty_and_unknown_keys():
    """빈 값과 틀에 없는 key가 제거되는지 검증한다."""
    fields = {
        "name": "사례 A",
        "title": "별칭으로 들어온 값",
        "date": "   ",
        "hallucinated": "엉뚱한 키",
    }
    cleaned = filter_ai_fields(fields, SAMPLE_TD)
    assert cleaned == {"name": "사례 A", "title": "별칭으로 들어온 값"}


def test_filter_ai_fields_without_templatedata_keeps_nonempty():
    """TemplateData가 없으면 빈 값만 제거하고 key는 유지하는지 검증한다."""
    cleaned = filter_ai_fields({"a": "1", "b": "", "c": None}, None)
    assert cleaned == {"a": "1"}
