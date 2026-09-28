"""틀 목록·차단 정책 테스트."""

from unittest.mock import patch

from app.services.templates import (
    blocked_template_message,
    is_template_allowed,
    list_templates_for_ui,
    validate_template_allowed,
)

CASE_TD = {
    "description": "사례 틀",
    "params": {"name": {"required": True}, "x": {}},
    "param_order": ["name", "x"],
}


@patch("app.services.templates.list_template_names", return_value=["인물정보", "Case", "후기"])
@patch("app.services.templates.get_templates_data", side_effect=lambda names: {"Case": CASE_TD})
def test_list_templates_for_ui(mock_td, _mock_names):
    items = list_templates_for_ui()
    assert [t["name"] for t in items] == ["Case", "인물정보"]
    case = items[0]
    assert case["has_template_data"] is True
    assert case["required"] == ["name"]
    assert case["optional"] == ["x"]
    assert mock_td.call_args.args[0] == ["인물정보", "Case"]


@patch("app.services.templates.list_template_names", return_value=["Case"])
@patch("app.services.templates.get_templates_data", return_value={})
def test_list_templates_for_ui_is_cached(_mock_td, mock_names):
    list_templates_for_ui()
    list_templates_for_ui()
    assert mock_names.call_count == 1


def test_is_template_allowed_blocks_review_template():
    assert is_template_allowed("후기") is False
    assert is_template_allowed("틀:후기") is False
    assert is_template_allowed("Template:후기") is False
    assert is_template_allowed("인물정보") is True


def test_validate_template_allowed():
    assert validate_template_allowed("후기") == blocked_template_message("후기")
    assert validate_template_allowed("인물정보") is None
    assert validate_template_allowed("") is None
    assert validate_template_allowed(None) is None
