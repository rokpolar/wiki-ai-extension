from unittest.mock import patch

from template_service import list_templates_for_ui


@patch("template_service.settings")
@patch("template_service.list_mediawiki_template_names", return_value=["Case", "인물정보"])
@patch("template_service.get_template_data")
def test_list_templates_for_ui_from_wiki(mock_td, mock_wiki, mock_settings):
    """위키에서 템플릿 목록과 TemplateData를 UI용으로 변환하는지 검증한다."""
    mock_settings.is_mediawiki_mock = False
    mock_td.side_effect = lambda name: (
        {
            "description": "사례 틀",
            "params": {"name": {"required": True}},
            "param_order": ["name"],
        }
        if name == "Case"
        else None
    )

    items = list_templates_for_ui()
    assert len(items) == 2
    assert all(t["source"] == "wiki" for t in items)
    case = next(t for t in items if t["name"] == "Case")
    assert case["has_template_data"] is True
    assert case["required"] == ["name"]


@patch("template_service.settings")
@patch("template_service.list_mediawiki_template_names", return_value=[])
def test_list_templates_for_ui_empty_when_wiki_empty(mock_wiki, mock_settings):
    """위키에 템플릿이 없으면 빈 목록을 반환하는지 검증한다."""
    mock_settings.is_mediawiki_mock = False
    assert list_templates_for_ui() == []


@patch("template_service.settings")
def test_list_templates_for_ui_mock_returns_empty(mock_settings):
    """mock 모드에서는 템플릿 목록을 반환하지 않는지 검증한다."""
    mock_settings.is_mediawiki_mock = True
    assert list_templates_for_ui() == []
