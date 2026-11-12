"""Error-class migration must preserve existing MCP, HTTP and CLI responses."""

import pytest

from app.api.mcp_drafts import _value_error
from app.core.errors import AppError, error_result
from app.drafts import management
from app.mcp_server.tools.documents import failure


@pytest.mark.parametrize(
    "code",
    [
        "draft_not_found",
        "immutable_execution_contract",
        "image_job_not_owned",
        "image_job_lease_lost",
        "image_rights_unverified",
        "invalid_cursor",
    ],
)
def test_code_errors_keep_existing_document_and_http_responses(code):
    previous = ValueError(code)
    migrated = AppError(code)
    assert str(migrated) == str(previous)
    assert (
        failure(migrated)
        == failure(previous)
        == {
            "outcome": "needs_revision",
            "published": False,
            "error_code": code,
            "next_action": (
                "Correct the input or ask a concrete question in this conversation; "
                "never fall back to a draft."
            ),
        }
    )
    old_http, new_http = _value_error(previous), _value_error(migrated)
    assert (new_http.status_code, new_http.code, new_http.message) == (
        old_http.status_code,
        old_http.code,
        old_http.message,
    )


def test_missing_draft_is_a_domain_error_still_caught_by_value_error(monkeypatch):
    monkeypatch.setattr(management.publication_store, "draft_for", lambda *_: None)
    with pytest.raises(ValueError, match="^draft_not_found$") as caught:
        management.require_draft(object(), "missing")
    assert isinstance(caught.value, AppError)
    assert _value_error(caught.value).status_code == 404


def test_translated_domain_error_keeps_its_existing_document_response():
    exc = AppError("invalid_document", "문서를 확인하세요.", status=409)
    assert str(exc) == "문서를 확인하세요."
    assert failure(exc) == {
        "outcome": "needs_revision",
        "published": False,
        "error_code": "invalid_document",
    }


@pytest.mark.parametrize("exc", [ValueError("backup_required"), AppError("backup_required")])
def test_cli_failure_does_not_gain_document_publication_fields(exc):
    assert error_result(exc, outcome=None, published=None, changed=False) == {
        "changed": False,
        "error_code": "backup_required",
    }


def test_draft_save_failure_does_not_gain_a_published_field():
    assert error_result(
        AppError("draft_not_found"),
        outcome="review",
        published=None,
        saved=False,
        next_actions=["get_product_draft_status"],
    ) == {
        "saved": False,
        "outcome": "review",
        "error_code": "draft_not_found",
        "next_actions": ["get_product_draft_status"],
    }
