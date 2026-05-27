from unittest.mock import patch

from template_service import list_templates_for_ui


@patch("template_service.settings")
@patch("template_service.list_mediawiki_template_names", return_value=["Case", "인물정보"])
def test_list_templates_for_ui_merges_wiki_and_local(mock_wiki, mock_settings):
    mock_settings.is_mediawiki_mock = False
    items = list_templates_for_ui()
    names = [t["name"] for t in items]
    assert "Case" in names
    assert "인물정보" in names
    case = next(t for t in items if t["name"] == "Case")
    assert case["source"] == "wiki"
    assert "기관정보" in names
    local = next(t for t in items if t["name"] == "기관정보")
    assert local["source"] == "local"


@patch("template_service.settings")
@patch("template_service.list_mediawiki_template_names", return_value=[])
def test_list_templates_for_ui_mock_uses_local(mock_wiki, mock_settings):
    mock_settings.is_mediawiki_mock = True
    items = list_templates_for_ui()
    assert all(t["source"] == "local" for t in items)
    assert len(items) >= 2
