"""Stored product status is read-only, account-scoped and points to document tools."""

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

import app.storage.db as db
from app.core.config import settings
from app.drafts import status as workflow
from app.publication import approvals as publication_store
from tests.drafts.test_automation_policy import edit_env
from tests.drafts.test_draft_publication import PRINCIPAL


def snapshot():
    with sqlite3.connect(f"file:{settings.PLUGIN_DB_PATH}?mode=ro", uri=True) as conn:
        return list(conn.iterdump())


def test_status_does_not_create_a_missing_database():
    result = workflow.status("alice", product_id="case:example:model", principal=PRINCIPAL)
    assert result["state"] == "not_started"
    assert result["next_actions"] == ["prepare_document"]
    assert not Path(settings.PLUGIN_DB_PATH).exists()


def test_frozen_record_and_private_draft_are_read_without_initialization(monkeypatch):
    _, record, saved, draft = edit_env(monkeypatch)
    publication_store.bind_owner(PRINCIPAL)
    before = snapshot()

    def forbidden():
        raise AssertionError("Read-only status opened a write-capable connection")

    monkeypatch.setattr("app.storage.db.connect", forbidden)
    result = workflow.status("alice", product_id=record["product_id"], principal=PRINCIPAL)
    assert result["state"] == "draft_saved"
    assert result["draft_id"] == draft["draft_id"]
    assert result["record_hash"] == saved["record_hash"]
    assert result["next_actions"] == ["get_wiki_draft", "prepare_document"]
    assert not result["wiki_comparison_performed"]
    assert snapshot() == before


@pytest.mark.parametrize(
    "principal",
    [replace(PRINCIPAL, account_id="another-account"), replace(PRINCIPAL, wiki_id="other-wiki")],
)
def test_status_rejects_a_different_bound_account_or_wiki(monkeypatch, principal):
    _, record, _, _ = edit_env(monkeypatch)
    publication_store.bind_owner(PRINCIPAL)
    before = snapshot()
    with pytest.raises(PermissionError):
        workflow.status("alice", product_id=record["product_id"], principal=principal)
    assert snapshot() == before


def test_general_document_receipts_are_scoped_to_owner_and_account():
    publication_store.bind_owner(PRINCIPAL)
    with db.connect() as conn:
        for submission, owner, account in [
            ("own", "alice", PRINCIPAL.account_id),
            ("other-owner", "bob", "bob-account"),
            ("other-account", "alice", "old-account"),
        ]:
            conn.execute(
                "INSERT INTO document_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    submission,
                    owner,
                    account,
                    PRINCIPAL.wiki_id,
                    None,
                    "General Article",
                    "h",
                    12,
                    "u",
                    100,
                    "{}",
                ),
            )
    before = snapshot()
    result = workflow.status("alice", wiki_title="General_Article", principal=PRINCIPAL)
    assert result["state"] == "published"
    assert [p["submission_id"] for p in result["publications"]] == ["own"]
    assert result["next_actions"] == ["prepare_document"]
    assert not result["wiki_comparison_performed"]
    assert snapshot() == before


def test_old_document_publication_does_not_settle_a_newer_record(monkeypatch):
    _, record, _, draft = edit_env(monkeypatch)
    publication_store.bind_owner(PRINCIPAL)
    with db.connect() as conn:
        conn.execute("UPDATE drafts SET status='cancelled' WHERE draft_id=?", (draft["draft_id"],))
        conn.execute(
            "INSERT INTO document_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "old",
                "alice",
                PRINCIPAL.account_id,
                PRINCIPAL.wiki_id,
                record["product_id"],
                draft["page_title"],
                "h",
                9,
                "u",
                0,
                "{}",
            ),
        )
    before = snapshot()
    result = workflow.status("alice", product_id=record["product_id"], principal=PRINCIPAL)
    assert result["state"] == "record_saved"
    assert result["outcome"] is None
    assert len(result["publications"]) == 1
    assert snapshot() == before
