from template_loader import build_schema_prompt_section, get_template_schema, list_templates


def test_get_template_schema_known():
    schema = get_template_schema("인물정보")
    assert "이름" in schema["required"]


def test_get_template_schema_unknown_falls_back_to_default():
    schema = get_template_schema("존재하지않는틀")
    assert "required" in schema


def test_list_templates_excludes_default():
    names = [t["name"] for t in list_templates()]
    assert "인물정보" in names
    assert "default" not in names


def test_build_schema_prompt_section_includes_required():
    prompt = build_schema_prompt_section("인물정보")
    assert "이름" in prompt
