from template_loader import (
    build_field_prompt_section,
    build_templatedata_prompt_section,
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
        "summary": {
            "label": "",
            "description": "",
            "required": False,
            "suggested": False,
            "type": "wiki-page-name",
            "default": "",
            "aliases": [],
        },
    },
    "param_order": ["name", "date", "summary"],
}


def test_build_templatedata_prompt_includes_all_params():
    prompt = build_templatedata_prompt_section("Case", SAMPLE_TD)
    assert "Case" in prompt
    assert "`name`" in prompt
    assert "`date`" in prompt
    assert "`summary`" in prompt
    assert "필수" in prompt
    assert "권장" in prompt
    assert "선택" in prompt
    assert "별칭: title" in prompt
    assert "type=date" in prompt


def test_build_field_prompt_prefers_templatedata():
    prompt = build_field_prompt_section("Case", SAMPLE_TD)
    assert "MediaWiki TemplateData" in prompt
    assert "`name`" in prompt


def test_build_field_prompt_falls_back_to_local_schema():
    prompt = build_field_prompt_section("인물정보", None)
    assert "로컬 스키마" in prompt
    assert "이름" in prompt


def test_build_field_prompt_falls_back_on_empty_templatedata():
    prompt = build_field_prompt_section("인물정보", {"params": {}})
    assert "로컬 스키마" in prompt
