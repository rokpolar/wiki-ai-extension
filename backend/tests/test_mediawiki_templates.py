from mediawiki_client import strip_template_namespace


def test_strip_template_namespace_korean():
    assert strip_template_namespace("틀:인물정보") == "인물정보"


def test_strip_template_namespace_english():
    assert strip_template_namespace("Template:Infobox") == "Infobox"


def test_strip_template_namespace_plain():
    assert strip_template_namespace("인물정보") == "인물정보"
