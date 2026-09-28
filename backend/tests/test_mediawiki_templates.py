from app.integrations.mediawiki import strip_template_namespace


def test_strip_template_namespace_korean():
    """한국어 '틀:' 접두사를 제거하는지 검증한다."""
    assert strip_template_namespace("틀:인물정보") == "인물정보"


def test_strip_template_namespace_english():
    """영어 'Template:' 접두사를 제거하는지 검증한다."""
    assert strip_template_namespace("Template:Infobox") == "Infobox"


def test_strip_template_namespace_plain():
    """접두사 없는 템플릿 이름은 그대로 반환하는지 검증한다."""
    assert strip_template_namespace("인물정보") == "인물정보"
