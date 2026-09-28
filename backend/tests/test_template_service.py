from unittest.mock import patch

from app.services.templates import (
    blocked_template_message,
    is_template_allowed,
    list_templates_for_ui,
    validate_template_allowed,
)


@patch("app.services.templates.settings")
@patch("app.services.templates.list_mediawiki_template_names", return_value=["Case", "인물정보"])
@patch("app.services.templates.get_template_data")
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


@patch("app.services.templates.settings")
@patch("app.services.templates.list_mediawiki_template_names", return_value=[])
def test_list_templates_for_ui_empty_when_wiki_empty(mock_wiki, mock_settings):
    """위키에 템플릿이 없으면 빈 목록을 반환하는지 검증한다."""
    mock_settings.is_mediawiki_mock = False
    assert list_templates_for_ui() == []


@patch("app.services.templates.settings")
def test_list_templates_for_ui_mock_returns_empty(mock_settings):
    """mock 모드에서는 템플릿 목록을 반환하지 않는지 검증한다."""
    mock_settings.is_mediawiki_mock = True
    assert list_templates_for_ui() == []


def test_is_template_allowed_blocks_review_template():
    """후기 틀은 AI Extension에서 사용할 수 없어야 한다."""
    assert is_template_allowed("후기") is False
    assert is_template_allowed("틀:후기") is False
    assert is_template_allowed("Template:후기") is False
    assert is_template_allowed("인물정보") is True


def test_validate_template_allowed_returns_message_for_blocked():
    """차단된 틀 이름이면 오류 메시지를 반환하는지 검증한다."""
    assert validate_template_allowed("후기") == blocked_template_message("후기")
    assert validate_template_allowed("인물정보") is None
    assert validate_template_allowed("") is None


@patch("app.services.templates.settings")
@patch("app.services.templates.list_mediawiki_template_names", return_value=["후기", "인물정보"])
@patch("app.services.templates.get_template_data", return_value=None)
def test_list_templates_for_ui_excludes_blocked(mock_td, mock_wiki, mock_settings):
    """차단된 틀은 목록에서 제외되는지 검증한다."""
    mock_settings.is_mediawiki_mock = False
    items = list_templates_for_ui()
    names = {t["name"] for t in items}
    assert "후기" not in names
    assert "인물정보" in names
