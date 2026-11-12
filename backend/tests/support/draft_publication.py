"""Shared draft publication test support."""

import app.storage.draft_rows as draft_rows
from app.core.principal import DraftPrincipal
from app.integrations.mediawiki.revisions import PageSnapshot
from app.publication import approvals as publication_store
from tests.support.policy_drafts import _draft_env, _new_draft, _Wiki

PRINCIPAL = DraftPrincipal("alice", "test-wiki", 1, "test-account")


def prepared(monkeypatch):
    wiki = _Wiki(PageSnapshot("FormD T1 V2.1", False, None, None, "", "u"))
    _draft_env(monkeypatch, wiki)
    created = _new_draft()
    return wiki, draft_rows.get_draft(created["draft_id"], "alice")


def approved(draft):
    request = publication_store.issue_request(draft, PRINCIPAL, "web", "test-correlation")
    return publication_store.decide(request["approval_id"], draft, PRINCIPAL, True)
