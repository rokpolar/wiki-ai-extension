"""Regressions for real unsupported approval transport and unsafe publication recovery."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

import app.drafts.store as draft_store
import app.storage.db as db
import app.storage.draft_rows as draft_rows
from app.core.principal import DraftPrincipal
from app.drafts import management as draft_management
from app.drafts import publish as publication
from app.drafts import service as drafts
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.linking import stale_status
from app.publication import approvals as publication_store
from app.publication import attempts as publication_attempts
from tests.publication_helpers import publish_draft
from tests.storage_fixtures import seed_record
from tests.support.draft_publication import PRINCIPAL, approved, prepared
from tests.support.fake_wiki import (
    make_drafts_history_recovery_identifies_original_revision_after_later_edit,
)
from tests.support.policy_drafts import _draft_env, _new_draft, _Wiki


def test_actual_concurrent_publish_calls_edit_once(monkeypatch):
    wiki, draft = prepared(monkeypatch)
    approved(draft)

    def run(_):
        return asyncio.run(
            publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, range(4)))
    assert any(result["published"] for result in results)
    assert len(wiki.saved) == 1
    assert draft_rows.get_publication(draft["draft_id"])["revision_id"] == 11


def test_slow_wiki_publication_does_not_block_the_event_loop(monkeypatch):
    from threading import Event, get_ident

    wiki, draft = prepared(monkeypatch)
    approved(draft)
    entered, release = Event(), Event()
    main_thread = get_ident()
    create = drafts.create_page

    def slow_create(*args, **kwargs):
        assert get_ident() != main_thread
        entered.set()
        assert release.wait(3), "event loop did not resume while wiki write was waiting"
        return create(*args, **kwargs)

    monkeypatch.setattr(drafts, "create_page", slow_create)

    async def exercise():
        task = asyncio.create_task(
            publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
        )
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            # Other requests can execute before the synchronous HTTP call ends.
            await asyncio.sleep(0)
            assert not task.done()
        finally:
            release.set()
        return await task

    assert asyncio.run(exercise())["published"]
    assert len(wiki.saved) == 1


@pytest.mark.parametrize("confirmed", [False, True])
def test_concurrent_claim_between_approval_lookup_and_fallback(monkeypatch, confirmed):
    wiki, draft = prepared(monkeypatch)
    consent = approved(draft)

    def claimed_during_lookup(*args):
        attempt, taken = publication_attempts.claim(draft, PRINCIPAL, consent)
        assert taken
        if confirmed:
            publication_attempts.confirm(draft, attempt, 11, "web")
        return None

    monkeypatch.setattr(publication_store, "approved_request", claimed_during_lookup)
    response = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert response["outcome"] == ("published" if confirmed else "publishing")
    assert response["published"] is confirmed
    if confirmed:
        assert response["revision_id"] == 11
    assert wiki.saved == []
    assert draft_rows.get_draft(draft["draft_id"], "alice")["status"] == (
        "published" if confirmed else "publishing"
    )
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM draft_approvals").fetchone()[0] == 1


def test_uncertain_expired_attempt_requires_new_web_consent(monkeypatch):
    wiki, draft = prepared(monkeypatch)
    attempt, _ = publication_attempts.claim(draft, PRINCIPAL, approved(draft))
    publication_attempts.fail(attempt, "network_timeout", True)
    with db.connect() as conn:
        conn.execute("UPDATE draft_publish_attempts SET submitted_at=0")
        conn.execute("UPDATE draft_approvals SET expires_at=0")
    response = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert response["outcome"] == "approval_required" and wiki.saved == []
    publication.web_decision(
        PRINCIPAL,
        draft["draft_id"],
        draft["content_hash"],
        {},
        "approve",
        response["approval_request_id"],
    )
    retried = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert retried["published"] and len(wiki.saved) == 1
    assert (
        publication_attempts.active_attempt(draft["draft_id"], PRINCIPAL)["attempt_id"]
        == attempt["attempt_id"]
    )


def test_interrupted_claim_recovers_after_lease_without_duplicate_attempt(monkeypatch):
    wiki, draft = prepared(monkeypatch)
    attempt, _ = publication_attempts.claim(draft, PRINCIPAL, approved(draft))
    with db.connect() as conn:
        conn.execute("UPDATE draft_publish_attempts SET submitted_at=0")
    response = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert response["published"] and len(wiki.saved) == 1
    assert (
        publication_attempts.active_attempt(draft["draft_id"], PRINCIPAL)["attempt_id"]
        == attempt["attempt_id"]
    )


def test_unavailable_all_channels_returns_manual_text_not_waiting(monkeypatch):
    from app.core.config import settings

    wiki, draft = prepared(monkeypatch)
    monkeypatch.setattr(settings, "PLUGIN_WEB_APPROVAL_ENABLED", False)
    response = asyncio.run(
        publication.publish(
            PRINCIPAL,
            draft["draft_id"],
            draft["content_hash"],
            {},
        )
    )
    assert (
        response["outcome"] == "approval_unavailable" and response["wikitext"] == draft["wikitext"]
    )
    assert "action=edit" in response["edit_url"]
    assert (
        draft_rows.get_draft(draft["draft_id"], "alice")["status"] == "approval_unavailable"
        and wiki.saved == []
    )


def test_permission_error_does_not_become_approval_failure(monkeypatch):
    from app.integrations.mediawiki.errors import WikiPermissionError

    _, draft = prepared(monkeypatch)

    def denied(*args, **kwargs):
        raise WikiPermissionError("denied")

    monkeypatch.setattr(drafts, "create_page", denied)
    approved(draft)
    response = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert response["outcome"] == "permission_denied" and not response["published"]


def test_record_hash_change_after_approval_is_blocked(monkeypatch):
    from copy import deepcopy

    from tests.support.record_contract import case_record

    wiki, draft = prepared(monkeypatch)
    record = case_record()
    # Bind the actual draft before exercising a later Record-hash race.
    record.update(product_id="case:formd:t1v21", manufacturer="FormD", model="T1 V2.1")
    record["sources"][0]["applies_to"]["model"] = record["model"]
    saved = seed_record("alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO draft_products VALUES (?,?,?,?)",
            (draft["draft_id"], "alice", record["product_id"], saved["record_hash"]),
        )
    draft_store.save_completion(
        draft["draft_id"],
        "alice",
        {
            "product_id": record["product_id"],
            "record_hash": saved["record_hash"],
            "content_hash": draft["content_hash"],
            "policy_version": draft["policy_version"],
            "schema_version": draft["schema_version"],
            "outcome": "draft_reported",
            "review_items": [],
        },
    )

    approved(draft)
    # The Record changes after the human approved but before the write.
    changed = deepcopy(record)
    changed["fields"]["volume"]["value"] = 12
    assert seed_record("alice", changed, wiki_title=None, wiki_revision_id=None, infobox_hash=None)[
        "saved"
    ]
    response = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert response["error_code"] == "record_version_conflict" and wiki.saved == []


def test_revalidation_keeps_refs_files_categories_and_idempotency(monkeypatch):
    from tests.support.draft_listing import copy_draft

    _, parent = prepared(monkeypatch)
    text = (
        parent["wikitext"]
        + "\n출처가 있다.<ref>[https://maker.example/spec 사양]</ref>\n[[파일:case.png]]\n[[분류:케이스]]"
    )
    draft = copy_draft(parent, title=parent["page_title"], parent=parent["draft_id"], text=text)
    with db.connect() as conn:
        conn.execute(
            "UPDATE drafts SET policy_version='old' WHERE draft_id=?", (draft["draft_id"],)
        )
    monkeypatch.setattr(
        draft_management, "get_template_data", lambda _: {"params": {"이름": {}, "사진": {}}}
    )
    result = draft_management.revalidate(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "preserve-key"
    )
    assert draft_rows.get_draft(result["draft_id"], "alice")["wikitext"] == text
    assert draft_rows.get_draft(draft["draft_id"], "alice")["wikitext"] == text


def test_web_approval_is_not_publication_and_retries_edit_once(monkeypatch):
    wiki, draft = prepared(monkeypatch)
    decision = publication.web_decision(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "approve"
    )
    assert decision["published"] is False and wiki.saved == []
    first = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    second = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert first["published"] and second["already"]
    assert first["revision_id"] == second["revision_id"] == 11
    assert len(wiki.saved) == 1


def test_expired_and_account_mismatched_approvals_are_rejected(monkeypatch):
    _, draft = prepared(monkeypatch)
    request = approved(draft)
    stranger = DraftPrincipal("bob", "test-wiki", 2, "other-account")
    with pytest.raises(ValueError, match="approval_binding_conflict"):
        publication_store.decide(request["approval_id"], draft, stranger, True)
    with db.connect() as conn:
        conn.execute("UPDATE draft_approvals SET expires_at=0")
    with pytest.raises(ValueError, match="approval_expired"):
        publication_attempts.claim(draft, PRINCIPAL, request)
    assert publication_attempts.active_attempt(draft["draft_id"], PRINCIPAL) is None


def test_rejection_revokes_other_approved_channels(monkeypatch):
    _, draft = prepared(monkeypatch)
    approved(draft)
    reject = publication_store.issue_request(draft, PRINCIPAL, "mcp_elicitation", "reject")
    publication_store.decide(reject["approval_id"], draft, PRINCIPAL, False)
    assert publication_store.approved_request(draft, PRINCIPAL) is None
    assert draft_rows.get_draft(draft["draft_id"], "alice")["status"] == "approval_rejected"


def test_concurrent_claims_consume_one_approval(monkeypatch):
    _, draft = prepared(monkeypatch)
    approval = approved(draft)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda _: publication_attempts.claim(draft, PRINCIPAL, approval), range(4))
        )
    assert sum(created for _, created in results) == 1
    assert len({attempt["attempt_id"] for attempt, _ in results}) == 1
    with pytest.raises(ValueError, match="publication_in_progress"):
        publication_store.decide(approval["approval_id"], draft, PRINCIPAL, False)


def test_missing_publication_revision_never_succeeds(monkeypatch):
    wiki, draft = prepared(monkeypatch)
    monkeypatch.setattr(
        drafts,
        "create_page",
        lambda *a, **kw: PageSnapshot(draft["page_title"], True, None, "t", draft["wikitext"], "u"),
    )
    approved(draft)
    result = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert result["published"] is False
    assert draft_rows.get_publication(draft["draft_id"]) is None
    assert wiki.saved == []


def test_revision_change_after_approval_blocks_write(monkeypatch):
    wiki, draft = prepared(monkeypatch)

    approved(draft)
    # Someone edits the page after the approval and before the write.
    wiki.page = PageSnapshot(draft["page_title"], True, 99, "t", "other", "u")
    result = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert result["outcome"] == "stale_draft" and wiki.saved == []


def test_history_recovery_identifies_original_revision_after_later_edit(monkeypatch):
    from app.integrations.mediawiki import revisions

    _, draft = prepared(monkeypatch)
    attempt, _ = publication_attempts.claim(draft, PRINCIPAL, approved(draft))
    original = {
        "revid": 11,
        "parentid": 0,
        "userid": 1,
        "comment": f"posted [SFFWiki {attempt['attempt_id']}]",
        "slots": {"main": {"content": draft["wikitext"]}},
    }
    later = {
        **original,
        "revid": 12,
        "parentid": 11,
        "comment": "other edit",
        "slots": {"main": {"content": "newer text"}},
    }

    HistoryApi = make_drafts_history_recovery_identifies_original_revision_after_later_edit(
        draft, later, original
    )

    monkeypatch.setattr(revisions, "WikiApi", HistoryApi)
    # Restore the real implementation replaced by the shared older fixture.
    import importlib

    original_finder = importlib.reload(revisions).find_published_revision
    monkeypatch.setattr(revisions, "WikiApi", HistoryApi)
    recovered = original_finder(draft, attempt, wiki_cookies={})
    assert recovered.revision_id == 11
    original["comment"] = "unrelated identical text"
    assert original_finder(draft, attempt, wiki_cookies={}) is None
    original["comment"] = f"posted [SFFWiki {attempt['attempt_id']}]"
    original["userid"] = 2
    assert original_finder(draft, attempt, wiki_cookies={}) is None


def test_revalidate_keeps_original_text_and_parent_version(monkeypatch):
    _, draft = prepared(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "UPDATE drafts SET policy_version='old' WHERE draft_id=?", (draft["draft_id"],)
        )
    monkeypatch.setattr(
        draft_management, "get_template_data", lambda _: {"params": {"이름": {}, "사진": {}}}
    )
    child = draft_management.revalidate(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "retry-key"
    )
    retry = draft_management.revalidate(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "retry-key"
    )
    assert child["draft_id"] != draft["draft_id"] and child["draft_id"] == retry["draft_id"]
    assert draft_rows.get_draft(child["draft_id"], "alice")["wikitext"] == draft["wikitext"]
    assert draft_rows.get_draft(draft["draft_id"], "alice")["policy_version"] == "old"
    assert (
        draft_management.detail(PRINCIPAL, child["draft_id"], {})["versions"][0]["parent_draft_id"]
        == draft["draft_id"]
    )


def test_revalidate_retry_recovers_checkpoint_after_wiki_changes(monkeypatch):
    wiki, draft = prepared(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "UPDATE drafts SET policy_version='old' WHERE draft_id=?", (draft["draft_id"],)
        )
    monkeypatch.setattr(
        draft_management, "get_template_data", lambda _: {"params": {"이름": {}, "사진": {}}}
    )
    saved = draft_management.revalidate(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "lost-response"
    )
    wiki.page = PageSnapshot(draft["page_title"], True, 101, "t", "later edit", "u")
    recovered = draft_management.revalidate(
        PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "lost-response"
    )
    assert recovered["already"] and recovered["draft_id"] == saved["draft_id"]
    with pytest.raises(ValueError, match="idempotency_conflict"):
        draft_management.revalidate(
            PRINCIPAL,
            draft["draft_id"],
            draft["content_hash"],
            {},
            "lost-response",
            product_id="other",
        )


def test_web_csrf_and_own_only_reads(monkeypatch, user_client, admin_client):
    from app.api import mcp_drafts
    from app.services.auth import COOKIE_NAME

    _, draft = prepared(monkeypatch)
    monkeypatch.setattr(
        mcp_drafts.principal,
        "resolve",
        lambda username, cookies: PRINCIPAL
        if username == "TestUser"
        else DraftPrincipal("AdminUser", "test-wiki", 2, "admin-account"),
    )
    user_client.cookies.set(COOKIE_NAME, "test-session")
    token = user_client.get("/api/mcp-drafts/csrf").json()["csrf_token"]
    url = f"/api/mcp-drafts/{draft['draft_id']}/approval"
    body = {"content_hash": draft["content_hash"], "decision": "approve"}
    assert user_client.post(url, json=body).status_code == 403
    assert (
        user_client.post(
            url, json=body, headers={"Origin": "https://evil.test", "X-CSRF-Token": token}
        ).status_code
        == 403
    )
    # The admin fixture installs global overrides, so explicitly choose the caller here.
    from app.main import app
    from app.services.auth import require_approved_session
    from tests.conftest import USER_SESSION

    app.dependency_overrides[require_approved_session] = lambda: dict(USER_SESSION)
    assert (
        user_client.post(
            url,
            json={**body, "approved": True},
            headers={"Origin": "https://wiki.test", "X-CSRF-Token": token},
        ).status_code
        == 422
    )
    response = user_client.post(
        url, json=body, headers={"Origin": "https://wiki.test", "X-CSRF-Token": token}
    )
    assert response.status_code == 200 and response.json()["published"] is False
    from tests.conftest import ADMIN_SESSION

    app.dependency_overrides[require_approved_session] = lambda: dict(ADMIN_SESSION)
    assert admin_client.get(f"/api/mcp-drafts/{draft['draft_id']}").status_code == 404


def test_unapproved_draft_stays_retryable_and_offers_web_approval(monkeypatch):
    wiki = _Wiki(PageSnapshot("FormD T1 V2.1", False, None, None, "", "u"))
    _draft_env(monkeypatch, wiki)
    draft = _new_draft()
    result = asyncio.run(
        publish_draft(
            draft_id=draft["draft_id"],
            content_hash=draft["content_hash"],
        )
    )
    assert result["outcome"] == "approval_required"
    assert result["approval_channel"] == "web"
    assert result["recoverable"] is True
    assert "approval_request_id=" in result["approval_url"]
    assert draft_rows.get_draft(draft["draft_id"], "alice")["status"] == "approval_required"
    assert wiki.saved == []


def test_equal_wiki_text_does_not_bypass_requested_hash(monkeypatch):
    wiki = _Wiki(PageSnapshot("FormD T1 V2.1", False, None, None, "", "u"))
    _draft_env(monkeypatch, wiki)
    draft = _new_draft()
    text = draft_rows.get_draft(draft["draft_id"], "alice")["wikitext"]
    wiki.page = PageSnapshot("FormD T1 V2.1", True, 9, "t", text, "u")
    result = asyncio.run(publish_draft(draft_id=draft["draft_id"], content_hash="0" * 64))
    assert result["published"] is False
    assert result["error_code"] == "hash_mismatch"
    assert draft_rows.get_publication(draft["draft_id"]) is None


def test_equal_wiki_text_without_authorized_attempt_is_not_our_publication(monkeypatch):
    wiki = _Wiki(PageSnapshot("FormD T1 V2.1", False, None, None, "", "u"))
    _draft_env(monkeypatch, wiki)
    draft = _new_draft()
    text = draft_rows.get_draft(draft["draft_id"], "alice")["wikitext"]
    wiki.page = PageSnapshot("FormD T1 V2.1", True, 9, "t", text, "u")
    result = asyncio.run(
        publish_draft(draft_id=draft["draft_id"], content_hash=draft["content_hash"])
    )
    assert result["published"] is False
    assert result["error_code"] == "stale"
    assert draft_rows.get_publication(draft["draft_id"]) is None


def test_missing_new_record_target_is_not_stale():
    assert stale_status(
        {"wiki_title": "SSUPD Meshlicious", "wiki_revision_id": None},
        PageSnapshot("SSUPD Meshlicious", False, None, None, "", "u"),
    ) == {"stale": False, "reason": None}


def _interrupted_attempt(monkeypatch, status="publishing"):
    """An old attempt whose publisher went silent."""
    wiki, draft = prepared(monkeypatch)
    attempt, _ = publication_attempts.claim(draft, PRINCIPAL, approved(draft))
    if status == "uncertain":
        publication_attempts.fail(attempt, "network_timeout", True)
    with db.connect() as conn:
        conn.execute("UPDATE draft_publish_attempts SET submitted_at=0")
    return wiki, draft, attempt


def _publish(draft):
    return asyncio.run(publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {}))


@pytest.mark.parametrize("step", ["expire_claim", "retry_uncertain"])
@pytest.mark.parametrize("confirmed", [True, False])
def test_attempt_settled_by_another_request_is_reread_not_rewritten(monkeypatch, step, confirmed):
    """The other publisher finishes between our expiry/retry and the next read."""
    status = "uncertain" if step == "retry_uncertain" else "publishing"
    wiki, draft, attempt = _interrupted_attempt(monkeypatch, status)
    real = getattr(publication_attempts, step)

    def settled_meanwhile(*args):
        outcome = real(*args)
        if confirmed:
            publication_attempts.confirm(draft, attempt, 11, "web")
        else:
            publication_attempts.fail(attempt, "permission_denied", False)
        return outcome

    monkeypatch.setattr(publication_attempts, step, settled_meanwhile)
    response = _publish(draft)
    assert wiki.saved == []
    assert response["published"] is confirmed
    assert response["correlation_id"] == attempt["correlation_id"]
    if confirmed:
        assert response["outcome"] == "published" and response["revision_id"] == 11
    else:
        assert response["outcome"] == "publishing"
        assert response["error_code"] == "publication_unconfirmed"


def test_unreadable_wiki_after_a_lost_attempt_stays_unconfirmed(monkeypatch):
    from app.integrations.mediawiki.errors import WikiApiError

    wiki, draft, attempt = _interrupted_attempt(monkeypatch)
    real_expire, real_reconcile, gone = publication_attempts.expire_claim, drafts.reconcile, []

    def expire(value):
        real_expire(value)
        publication_attempts.fail(attempt, "x", False)
        gone.append(True)

    def reconcile(*args, **kwargs):
        if gone:
            raise WikiApiError("down", transient=True)
        return real_reconcile(*args, **kwargs)

    monkeypatch.setattr(publication_attempts, "expire_claim", expire)
    monkeypatch.setattr(drafts, "reconcile", reconcile)
    response = _publish(draft)
    assert response["error_code"] == "publication_unconfirmed" and wiki.saved == []
