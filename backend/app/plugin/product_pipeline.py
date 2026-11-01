"""Two-call product workflow. Durable checkpoints, short transactions, host-owned consent."""

import json
import logging
import secrets
import time
import uuid

from requests import RequestException

from app.collection import dataset, queue, work
from app.core.async_io import run_sync
from app.core.config import settings
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import get_page_snapshot
from app.plugin import (
    automation,
    draft_management,
    publication,
    publication_store,
    saving,
    store,
    workflow,
)
from app.policy.editorial import policy_document
from app.products.normalize import identity_key
from app.products.projection import public_product_document
from app.products.schema import CATEGORIES, schema_document
from app.products.search import find_product_pages, is_example_title
from app.storage.pipeline import connect

logger = logging.getLogger(__name__)


def contract_key(category):
    return f"{work.CONTRACT_VERSION}:{EDITORIAL_POLICY_VERSION}:{PRODUCT_SCHEMA_VERSION}:{category}"


def prepare(
    principal,
    cookies,
    category,
    manufacturer,
    model,
    run_key,
    *,
    wiki_title="",
    item_id="",
    run_id="",
    include_contract=False,
    publication_intent="",
    draft_backend="legacy",
):
    if draft_backend not in {"legacy", "mediawiki"}:
        raise ValueError("invalid_draft_backend")
    if draft_backend == "mediawiki":
        from app.integrations.mediawiki.native import require_draft_namespace

        require_draft_namespace(cookies)
    if category not in CATEGORIES or not identity_key(manufacturer) or not identity_key(model):
        raise ValueError("concrete_product_identity_required")
    if not run_key.strip() or len(run_key) > 160:
        raise ValueError("run_key_required")
    owner = principal.username
    if draft_backend == "mediawiki" and not publication_intent:
        raise ValueError("explicit_publication_intent_required")
    if publication_intent not in {"", "draft", "publish"}:
        raise ValueError("invalid_publication_intent")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        contract = conn.execute(
            "SELECT mode,draft_backend FROM automation_run_contracts WHERE owner=? AND run_key=?",
            (owner, run_key),
        ).fetchone()
        if contract and contract["draft_backend"] != draft_backend:
            raise ValueError("immutable_execution_contract")
        if not contract and publication_intent:
            conn.execute(
                "INSERT INTO automation_run_contracts VALUES (?,?,?,?)",
                (owner, run_key, publication_intent, draft_backend),
            )
        intent = conn.execute(
            "SELECT mode FROM collection_intents WHERE owner=? AND run_key=?", (owner, run_key)
        ).fetchone()
        if intent and publication_intent and intent["mode"] != publication_intent:
            raise ValueError("collection_intent_conflict")
        if publication_intent and not intent:
            conn.execute(
                "INSERT INTO collection_intents VALUES (?,?,?)",
                (owner, run_key, publication_intent),
            )
        publication_intent = intent["mode"] if intent else publication_intent
    publication_store.bind_owner(principal)
    target = {"category": category, "manufacturer": manufacturer.strip(), "model": model.strip()}
    target_key = store.digest(
        {**target, "wiki_title": wiki_title, "item_id": item_id, "run_id": run_id}
    )
    with connect() as conn:
        previous = conn.execute(
            "SELECT * FROM product_preparations WHERE owner=? AND run_key=? AND target_key=?",
            (owner, run_key, target_key),
        ).fetchone()
    if previous:
        payload = json.loads(previous["payload_json"])
        if payload.get("draft_backend", "legacy") != draft_backend:
            raise ValueError("draft_backend_conflict")
        if payload["account_id"] != principal.account_id:
            raise PermissionError("account_binding_changed")
    else:
        matches = find_product_pages(product_name=model, manufacturer=manufacturer)
        exact = matches["exact_match"]
        if not matches["search_complete"] or matches["match_status"] == "ambiguous":
            return {
                "prepared": False,
                "outcome": "review",
                "error_code": "product_match_unresolved",
                "matches": matches,
            }
        title = wiki_title.strip() or (
            exact["page_title"] if exact else f"{manufacturer} {model}".strip()
        )
        if is_example_title(title) or (
            exact and identity_key(title) != identity_key(exact["page_title"])
        ):
            return {
                "prepared": False,
                "outcome": "review",
                "error_code": "product_target_conflict",
                "matches": matches,
            }
        # Related CPUs share family/tier tokens (e.g. Ryzen 7). Retain those
        # candidates, but a proven different full model cannot block creation.
        # Partial names, other categories and any uncertainty still need review.
        unresolved_candidates = [
            candidate
            for candidate in matches["probable_matches"]
            if category != "cpu" or candidate.get("distinct_cpu_model") is not True
        ]
        if not exact and unresolved_candidates:
            return {
                "prepared": False,
                "outcome": "review",
                "error_code": "product_match_unresolved",
                "matches": matches,
            }
        if not exact and identity_key(title) not in {
            identity_key(model),
            identity_key(f"{manufacturer} {model}"),
        }:
            raise ValueError("concrete_product_target_required")
        snapshot = get_page_snapshot(title, wiki_cookies=cookies)
        if not public_product_document(title, snapshot.wikitext):
            return {"prepared": False, "outcome": "review", "error_code": "non_product_document"}
        imported = work.import_products(owner, [target])["items"][0]
        product_id = imported["product_key"]
        if item_id or run_id:
            current = work.context(owner, item_id, run_id)
            if current["item"]["product_key"] != product_id:
                raise ValueError("work_product_mismatch")
        elif imported["state"] in {"awaiting_approval", "published", "done"}:
            with connect() as conn:
                row = conn.execute(
                    "SELECT run_id FROM work_items WHERE item_id=?", (imported["item_id"],)
                ).fetchone()
            item_id, run_id = imported["item_id"], row["run_id"]
            if not run_id:
                raise ValueError("legacy_settled_item_requires_reconciliation")
            current = work.context(owner, item_id, run_id)
        else:
            claimed = work.start(
                owner, "prepare:" + store.digest([run_key, target_key]), 1, [product_id]
            )
            if not claimed["items"]:
                return {
                    "prepared": False,
                    "outcome": "blocked",
                    "error_code": "work_unavailable",
                    "item": imported,
                }
            item_id, run_id = imported["item_id"], claimed["run_id"]
            current = work.context(owner, item_id, run_id)
        if current["item"]["state"] not in work.SETTLED:
            work.prepared(owner, item_id, run_id)
        record = store.get_product_record(product_id, owner)
        payload = {
            "prepared": True,
            "preparation_id": "prep_" + uuid.uuid4().hex,
            "account_id": principal.account_id,
            "run_key": run_key,
            "publication_intent": publication_intent,
            "product": {**target, "product_id": product_id},
            "page_title": title,
            "page_mode": "edit" if snapshot.exists else "new",
            "base_revision_id": snapshot.revision_id,
            "existing_wikitext": snapshot.wikitext,
            "record_hash": record["record_hash"] if record else "",
            "existing_record": record["record"] if record else None,
            "matches": matches,
            "item_id": item_id,
            "run_id": run_id,
            "checkpoint": current,
            "contract_key": contract_key(category),
            "contract_version": work.CONTRACT_VERSION,
            "policy_hash": store.digest(policy_document()),
            "schema_hash": store.digest(schema_document(category)),
        }
        if draft_backend == "mediawiki":
            from app.plugin import wiki_drafts
            from app.products.wiki_record import read as read_wiki_record

            native = get_page_snapshot(wiki_drafts.title_for(title), wiki_cookies=cookies)
            payload.update(
                draft_backend="mediawiki",
                visibility="public",
                native_draft=wiki_drafts.describe(native),
                native_wikitext=native.wikitext,
                research_snapshot=payload["existing_record"],
                receipt_token=secrets.token_urlsafe(32),
            )
            if snapshot.exists:
                payload["wiki_product"] = read_wiki_record(
                    snapshot, {**target, "product_id": product_id}
                )
                payload["existing_record"] = payload["wiki_product"]["record"]
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT OR IGNORE INTO product_preparations VALUES (?,?,?,?,?,?)",
                (
                    payload["preparation_id"],
                    owner,
                    run_key,
                    target_key,
                    json.dumps(payload, ensure_ascii=False),
                    time.time(),
                ),
            )
            payload = json.loads(
                conn.execute(
                    "SELECT payload_json FROM product_preparations WHERE owner=? AND run_key=? AND target_key=?",
                    (owner, run_key, target_key),
                ).fetchone()[0]
            )
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        policy_fresh = (
            conn.execute(
                "INSERT OR IGNORE INTO product_contract_receipts VALUES (?,?,?)",
                (owner, run_key, "policy:" + EDITORIAL_POLICY_VERSION),
            ).rowcount
            == 1
        )
        schema_fresh = (
            conn.execute(
                "INSERT OR IGNORE INTO product_contract_receipts VALUES (?,?,?)",
                (owner, run_key, "schema:" + PRODUCT_SCHEMA_VERSION + ":" + category),
            ).rowcount
            == 1
        )
    payload["publication_intent"] = publication_intent
    payload["checkpoint"] = work.context(owner, payload["item_id"], payload["run_id"])
    return {
        **payload,
        "product_id": payload["product"]["product_id"],
        "wiki_id": principal.wiki_id,
        "profile": {"username": owner, **principal.profile()},
        "submission_modes": ["draft", "publish"],
        "publication_policy": "Explicit user publication request uses submit_product(mode=publish) with host write permission; no additional server consent.",
        "legacy_automation_policy": automation.policy(principal),
        "contract_included": policy_fresh or schema_fresh or include_contract,
        **({"policy": policy_document()} if policy_fresh or include_contract else {}),
        **({"schema": schema_document(category)} if schema_fresh or include_contract else {}),
        "workflow": {
            "work_contract_version": work.CONTRACT_VERSION,
            "required_tools": ["prepare_product", "submit_product"],
            "lease_seconds": settings.WORK_LEASE_SEC,
            "steps": [
                "research every applicable schema infobox_research target, follow up missing specifications, then write",
                "submit_product(mode=publish for an explicit publish request, otherwise draft); ordinary Web writing uses prepare_document/validate_document/submit_document instead",
            ],
            "review_notes": "optional audit metadata; no SFF eligibility or per-issue explanation required",
        }
        if policy_fresh or include_contract
        else {"work_contract_version": work.CONTRACT_VERSION},
    }


def _load(principal, preparation_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM product_preparations WHERE preparation_id=? AND owner=?",
            (preparation_id, principal.username),
        ).fetchone()
    if not row:
        raise ValueError("preparation_not_found")
    prepared = json.loads(row["payload_json"])
    if prepared["account_id"] != principal.account_id:
        raise PermissionError("account_binding_changed")
    if prepared["contract_key"] != contract_key(prepared["product"]["category"]):
        raise ValueError("preparation_contract_changed")
    with connect() as conn:
        intent = (
            conn.execute(
                "SELECT mode FROM collection_intents WHERE owner=? AND run_key=?",
                (principal.username, prepared["run_key"]),
            ).fetchone()
            if "run_key" in prepared
            else None
        )
    prepared["publication_intent"] = (
        intent["mode"] if intent else prepared.get("publication_intent", "")
    )
    return prepared


def submission_result(principal, preparation_id, idempotency_key):
    """Read a persisted delivery without acquiring a write claim or replaying it."""
    with connect() as conn:
        from app.plugin.publication_history import receipt_for

        row = conn.execute(
            "SELECT p.payload_json,s.result_json,s.claim_expires_at,s.fingerprint FROM product_preparations p "
            "LEFT JOIN product_submissions s ON s.preparation_id=p.preparation_id AND s.request_key=? "
            "WHERE p.preparation_id=? AND p.owner=?",
            (idempotency_key, preparation_id, principal.username),
        ).fetchone()
        if row is None or not row["result_json"]:
            archived = receipt_for(
                conn,
                preparation_id,
                idempotency_key,
                owner=principal.username,
                account_id=principal.account_id,
            )
            if archived:
                return archived
    if row is None:
        raise ValueError("preparation_not_found")
    prepared = json.loads(row["payload_json"])
    if prepared["account_id"] != principal.account_id:
        raise PermissionError("account_binding_changed")
    if row["result_json"]:
        result = json.loads(row["result_json"])
        return result
    result = {
        "published": False,
        "status": "write_uncertain" if row["fingerprint"] else "not_submitted",
        "preparation_id": preparation_id,
        "idempotency_key": idempotency_key,
        "product_id": prepared["product"]["product_id"],
        "retry_same_submission": bool(row["fingerprint"]),
    }
    if row["claim_expires_at"] and row["claim_expires_at"] > time.time():
        result["status"] = "in_progress"
    return _with_receipt(
        principal,
        prepared,
        prepared.get("publication_intent", ""),
        idempotency_key,
        result,
        row["fingerprint"],
    )


def _with_receipt(principal, prepared, mode, request_key, result, request_hash=None):
    if prepared.get("draft_backend") == "mediawiki" and result.get("draft_id"):
        checkpoint = store.get_draft(result["draft_id"], principal.username)
        if checkpoint and checkpoint["refs"].get("native_draft"):
            result.update(
                native_draft=checkpoint["refs"]["native_draft"],
                visibility="public",
                draft_backend="mediawiki",
            )
    previous_receipt = result.get("receipt") or {}
    receipt = {
        "run_key": prepared["run_key"],
        "preparation_id": prepared["preparation_id"],
        "idempotency_key": request_key,
        "product_id": prepared["product"]["product_id"],
        "account_id": principal.account_id,
        "username": principal.username,
        "wiki_id": principal.wiki_id,
        "wiki_url": (settings.MW_PUBLIC_URL or settings.MW_SITE_URL).rstrip("/"),
        "product": prepared["product"],
        "mode": mode,
        "publication_intent": prepared.get("publication_intent") or mode,
        "record_hash": result.get("record_hash", prepared.get("record_hash", "")),
        "draft_id": result.get("draft_id"),
        "content_hash": result.get("content_hash"),
        "revision_id": result.get("revision_id") or result.get("published_revision_id"),
        "request_hash": request_hash or previous_receipt.get("request_hash"),
        "policy_hash": prepared.get("policy_hash"),
        "schema_hash": prepared.get("schema_hash"),
        "contract_version": prepared.get("contract_version"),
        "draft_backend": prepared.get("draft_backend", "legacy"),
        "visibility": "public" if prepared.get("draft_backend") == "mediawiki" else "private",
        "native_draft": result.get("native_draft"),
    }
    result["receipt"] = receipt
    return result


def _claim(preparation_id, key, fingerprint):
    token, now = uuid.uuid4().hex, time.time()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM product_submissions WHERE preparation_id=? AND request_key=?",
            (preparation_id, key),
        ).fetchone()
        if row and row["fingerprint"] != fingerprint:
            raise ValueError("idempotency_conflict")
        if row and row["result_json"]:
            return None, {**json.loads(row["result_json"]), "already": True}
        if conn.execute(
            "SELECT 1 FROM product_submissions WHERE preparation_id=? AND claim_token IS NOT NULL AND claim_expires_at>?",
            (preparation_id, now),
        ).fetchone():
            return None, {
                "outcome": "in_progress",
                "error_code": "submission_in_progress",
                "retry_same_submission": True,
            }
        prepared_row = conn.execute(
            "SELECT owner,payload_json FROM product_preparations WHERE preparation_id=?",
            (preparation_id,),
        ).fetchone()
        if prepared_row:
            product_id = json.loads(prepared_row["payload_json"])["product"]["product_id"]
            lock = conn.execute(
                "SELECT * FROM product_write_locks WHERE product_id=? AND expires_at>?",
                (product_id, now),
            ).fetchone()
            if lock:
                return None, {
                    "outcome": "in_progress",
                    "error_code": "product_submission_in_progress",
                    "retry_same_submission": True,
                }
            conn.execute(
                "INSERT INTO product_write_locks VALUES (?,?,?,?,?,?) ON CONFLICT(product_id) DO UPDATE SET owner=excluded.owner,preparation_id=excluded.preparation_id,request_key=excluded.request_key,token=excluded.token,expires_at=excluded.expires_at",
                (
                    product_id,
                    prepared_row["owner"],
                    preparation_id,
                    key,
                    token,
                    now + settings.WORK_LEASE_SEC,
                ),
            )
        conn.execute(
            "INSERT INTO product_submissions VALUES (?,?,?,?,?,NULL) ON CONFLICT(preparation_id,request_key) DO UPDATE SET claim_token=excluded.claim_token,claim_expires_at=excluded.claim_expires_at",
            (preparation_id, key, fingerprint, token, now + settings.WORK_LEASE_SEC),
        )
    return token, None


def _pulse(owner, prepared, key, token, *, parked=False):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        now = time.time()
        count = conn.execute(
            "UPDATE product_submissions SET claim_expires_at=? WHERE preparation_id=? AND request_key=? AND claim_token=? AND claim_expires_at>?",
            (now + settings.WORK_LEASE_SEC, prepared["preparation_id"], key, token, now),
        ).rowcount
        if not count:
            raise queue.QueueError("submission_lease_lost")
        locked = conn.execute(
            "UPDATE product_write_locks SET expires_at=? WHERE product_id=? AND token=? AND expires_at>?",
            (now + settings.WORK_LEASE_SEC, prepared["product"]["product_id"], token, now),
        ).rowcount
        if not locked:
            raise queue.QueueError("product_submission_lease_lost")
        row = work.require_item(conn, owner, prepared["item_id"], prepared["run_id"], active=False)
        if row["state"] == "awaiting_approval" and parked:
            return
        work.require_item(conn, owner, prepared["item_id"], prepared["run_id"])
        conn.execute(
            "UPDATE work_items SET lease_expires_at=? WHERE item_id=?",
            (now + settings.WORK_LEASE_SEC, prepared["item_id"]),
        )


def _release(preparation_id, key, token, result):
    with connect() as conn:
        conn.execute(
            "DELETE FROM product_write_locks WHERE preparation_id=? AND request_key=? AND token=?",
            (preparation_id, key, token),
        )
        updated = conn.execute(
            "UPDATE product_submissions SET claim_token=NULL,claim_expires_at=NULL,result_json=? WHERE preparation_id=? AND request_key=? AND claim_token=?",
            (
                json.dumps(result, ensure_ascii=False)
                if result and result.get("outcome") in {"published", "draft_reported"}
                else None,
                preparation_id,
                key,
                token,
            ),
        )
        if updated.rowcount and result:
            from app.plugin.publication_history import archive_receipt

            prepared = conn.execute(
                "SELECT payload_json FROM product_preparations WHERE preparation_id=?",
                (preparation_id,),
            ).fetchone()
            if prepared:
                archive_receipt(conn, json.loads(prepared[0]), key, result)


def _resume_private_draft(owner, p):
    """An explicit content submission may enrich an owned private draft, with CAS.

    Publication recovery is checked before this call. Never reopen published,
    blocked, or completed items, and never revive an expired active lease.
    """
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = work.require_item(conn, owner, p["item_id"], p["run_id"], active=False)
        allowed = {"awaiting_approval"}
        if p.get("publication_intent"):
            allowed |= {"published", "done"}
        if row["state"] not in allowed:
            return
        expected = p["checkpoint"]["item"].get("draft_id")
        record = store.get_product_record(p["product"]["product_id"], owner)
        if (
            not expected
            or row["draft_id"] != expected
            or not record
            or record["record_hash"] != p["record_hash"]
        ):
            raise ValueError("record_version_conflict")
        conn.execute(
            "UPDATE work_items SET state='eligible',lease_owner=?,lease_expires_at=?,updated_at=? WHERE item_id=?",
            (owner, time.time() + settings.WORK_LEASE_SEC, time.time(), p["item_id"]),
        )


def _active_product_attempt(owner, product_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT a.draft_id FROM draft_publish_attempts a JOIN draft_products p ON p.draft_id=a.draft_id "
            "WHERE p.owner=? AND p.product_id=? AND a.status IN ('publishing','uncertain') LIMIT 1",
            (owner, product_id),
        ).fetchone()
        return dict(row) if row else None


async def submit(
    principal,
    cookies,
    preparation_id,
    mode,
    *,
    record=None,
    body_wikitext="",
    full_wikitext="",
    draft_id="",
    source_review=None,
    reviews=None,
    related=None,
    representative_image_filename="",
    idempotency_key,
):
    if mode not in {"draft", "publish"}:
        raise ValueError("invalid_submission_mode")
    if not idempotency_key.strip() or len(idempotency_key) > 160:
        raise ValueError("idempotency_key_required")
    prepared = await run_sync(_load, principal, preparation_id)
    if record and record.get("document_status") == "test":
        raise ValueError("test_record_requires_sandbox_workflow")
    if prepared.get("publication_intent") and mode != prepared["publication_intent"]:
        raise ValueError("collection_intent_conflict")
    args = {
        "mode": mode,
        "record": record,
        "body": body_wikitext,
        "full": full_wikitext,
        "draft": draft_id,
        "sources": source_review,
        "reviews": reviews,
        "related": related,
        "photo_filename": representative_image_filename,
    }
    fingerprint = store.digest(args)
    token, previous = await run_sync(_claim, preparation_id, idempotency_key, fingerprint)
    if previous:
        return _with_receipt(principal, prepared, mode, idempotency_key, previous, fingerprint)
    key = preparation_id + ":" + idempotency_key
    result = None
    snapshot = None
    try:
        evidence_record = record or prepared.get("existing_record")
        if evidence_record:
            snapshot = await run_sync(
                dataset.capture,
                principal.username,
                prepared["product"]["product_id"],
                evidence_record,
                full_wikitext
                or body_wikitext
                or (prepared["checkpoint"].get("draft") or {}).get("wikitext", ""),
                {
                    "preparation_id": preparation_id,
                    "mode": mode,
                    "idempotency_key": idempotency_key,
                    "source_review": source_review,
                    "reviews": reviews,
                    "page_title": prepared["page_title"],
                    "publication_intent": prepared.get("publication_intent"),
                    "related": related,
                    "representative_image_filename": representative_image_filename,
                },
            )
        result = await _submit(
            principal, cookies, prepared, mode, args, key, idempotency_key, token
        )
        if result:
            _with_receipt(principal, prepared, mode, idempotency_key, result, fingerprint)
            old = prepared["checkpoint"].get("draft") or {}
            draft = (
                await run_sync(store.get_draft, result["draft_id"], principal.username)
                if result.get("draft_id")
                else None
            )
            new_hash = result.get("content_hash") or (draft or {}).get("content_hash")
            result.update(
                content_action="unchanged"
                if not new_hash
                else "created"
                if not old
                else "unchanged"
                if old.get("content_hash") == new_hash
                else "enriched",
                data_saved=bool(snapshot),
                before_content_hash=old.get("content_hash"),
            )
            if new_hash:
                result["content_hash"] = new_hash
            if snapshot:
                text = (draft or {}).get("wikitext", "")
                if result.get("published"):
                    actual = await run_sync(
                        get_page_snapshot, prepared["page_title"], wiki_cookies=cookies
                    )
                    text = actual.wikitext if actual.exists else ""
                photo = await run_sync(_photo_evidence, prepared["product"]["category"], text)
                photo["search_complete"] = False
                if not photo.get("reason") and not photo.get("included"):
                    photo["reason"] = "search_not_performed"
                if result.get("published"):
                    photo["checked_revision_id"] = actual.revision_id
                result["photo"] = photo
                _with_receipt(principal, prepared, mode, idempotency_key, result, fingerprint)
                result["snapshot_id"] = snapshot["snapshot_id"]
                await run_sync(
                    dataset.finish, principal.username, snapshot["snapshot_id"], result, photo=photo
                )
        return result
    except Exception as exc:
        if result and result.get("outcome") in {"published", "draft_reported"}:
            result["postprocess_error"] = type(exc).__name__
            result["data_saved"] = bool(snapshot)
            result["photo"] = {
                "included": False,
                "verified": False,
                "reason": "verification_unavailable",
            }
            if snapshot:
                try:
                    await run_sync(
                        dataset.finish,
                        principal.username,
                        snapshot["snapshot_id"],
                        result,
                        photo=result["photo"],
                    )
                except Exception:
                    result["dataset_outcome_pending"] = True
            return result
        if snapshot:
            await run_sync(
                dataset.finish,
                principal.username,
                snapshot["snapshot_id"],
                {"outcome": "blocked", "error_code": type(exc).__name__, "data_saved": True},
            )
        raise
    finally:
        # Partial failures remain resumable with the exact same arguments. Successful
        # historical results are immutable, even if another preparation later edits.
        await run_sync(_restore_unchanged_settled, principal.username, prepared, token)
        if result:
            _with_receipt(principal, prepared, mode, idempotency_key, result, fingerprint)
        await run_sync(_release, preparation_id, idempotency_key, token, result)


def _restore_unchanged_settled(owner, prepared, token):
    old = prepared["checkpoint"]["item"]
    if old["state"] not in {"awaiting_approval", "published", "done"}:
        return
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        lock = conn.execute(
            "SELECT 1 FROM product_write_locks WHERE product_id=? AND token=?",
            (prepared["product"]["product_id"], token),
        ).fetchone()
        row = work.require_item(conn, owner, prepared["item_id"], prepared["run_id"], active=False)
        current = store.get_product_record(prepared["product"]["product_id"], owner)
        if (
            lock
            and row["state"] == "eligible"
            and row["draft_id"] == old.get("draft_id")
            and (current or {}).get("record_hash", "") == prepared["record_hash"]
        ):
            conn.execute(
                "UPDATE work_items SET state=?,lease_owner=NULL,lease_expires_at=NULL WHERE item_id=?",
                (old["state"], prepared["item_id"]),
            )


def _photo_evidence(category, text):
    # Template fields vary; inspect the saved infobox only, never assume upload success.
    import mwparserfromhell

    from app.integrations.mediawiki.fileinfo import verify_wiki_file
    from app.products.linking import current_infobox

    code = mwparserfromhell.parse(text)
    expected = CATEGORIES[category]["template"].casefold()
    for template in code.filter_templates(recursive=False):
        name = str(template.name).strip().split(":", 1)[-1].strip()
        if name.casefold() != expected:
            continue
        fields = current_infobox(str(template), name)
        for name in ("사진", "대표사진", "대표 사진", "image", "photo", "썸네일"):
            filename = str(fields.get(name, "")).strip()
            if filename:
                checked = verify_wiki_file(filename)
                return {
                    "included": checked.get("status") == "verified",
                    "verified": checked.get("status") == "verified",
                    "filename": filename,
                    "reason": checked.get("error_code", ""),
                    "evidence": checked,
                }
        return {
            "included": False,
            "absence_verified": True,
            "reason": "representative_photo_unavailable",
        }
    return {"included": False, "reason": "representative_photo_unavailable"}


async def _submit(principal, cookies, p, mode, args, step_key, key, token):
    owner, product = principal.username, p["product"]
    product_id = product["product_id"]
    parked = bool(args["draft"] and not args["record"] and not args["body"] and not args["full"])
    if args["draft"] and not parked:
        raise ValueError("saved_draft_cannot_be_combined_with_new_content")

    async def pulse():
        await run_sync(_pulse, owner, p, key, token, parked=parked)

    def checkpoint(action, response=None):
        return store.request_checkpoint(owner, action, step_key, store.digest(args), response)

    cached_draft = await run_sync(checkpoint, "submit_draft")
    if cached_draft and mode == "draft":
        current = await run_sync(work.context, owner, p["item_id"], p["run_id"])
        completion = current["completion"]
        current_record = await run_sync(store.get_product_record, product_id, owner)
        if (
            current["item"]["state"] == "awaiting_approval"
            and current["item"]["draft_id"] == cached_draft["draft_id"]
            and completion
            and current_record
            and completion.get("outcome") == "draft_reported"
            and completion.get("record_hash") == current_record["record_hash"]
            and completion.get("content_hash") == cached_draft["content_hash"]
            and completion.get("policy_version") == EDITORIAL_POLICY_VERSION
            and completion.get("schema_version") == PRODUCT_SCHEMA_VERSION
        ):
            return {**completion, "item": current["item"], "already": True}
    revalidated = await run_sync(checkpoint, "submit_revalidated")
    recovery_id = (
        (revalidated or {}).get("draft_id") or args["draft"] or (cached_draft or {}).get("draft_id")
    )
    active = await run_sync(_active_product_attempt, owner, product_id)
    if active and active["draft_id"] != recovery_id:
        return {
            "outcome": "blocked",
            "error_code": "publication_in_progress",
            "draft_id": active["draft_id"],
            "next_action": "recover the existing submission; do not create another draft",
        }
    previous = await run_sync(store.get_publication, recovery_id) if recovery_id else None
    if recovery_id and mode == "publish" and (active or previous):
        recovery = await run_sync(publication_store.draft_for, principal, recovery_id)
        link = await run_sync(store.draft_product, recovery_id, owner)
        if (
            not recovery
            or not link
            or link["product_id"] != product_id
            or recovery["page_title"] != p["page_title"]
        ):
            raise ValueError("product_draft_identity_conflict")
        if not previous:
            await pulse()
        published = await publication.publish(
            principal, recovery_id, recovery["content_hash"], cookies, host_action=True
        )
        if published.get("published"):
            item = await run_sync(
                work.finish, owner, p["item_id"], p["run_id"], "published", recovery_id
            )
            return {**published, "item": item, "product_id": product_id}
        return {**published, "product_id": product_id}

    if args["draft"]:
        if not parked:
            raise ValueError("saved_draft_cannot_be_combined_with_new_content")
        draft = await run_sync(publication_store.draft_for, principal, args["draft"])
        if (
            p.get("draft_backend") == "mediawiki"
            and draft
            and not draft["refs"].get("native_draft")
        ):
            raise ValueError("legacy_draft_public_migration_forbidden")
        link = await run_sync(store.draft_product, args["draft"], owner)
        if (
            not draft
            or not link
            or link["product_id"] != product_id
            or draft["page_title"] != p["page_title"]
        ):
            raise ValueError("product_draft_identity_conflict")
        saved = await run_sync(store.get_product_record, product_id, owner)
        if (
            not saved
            or saved["record_hash"] != link["record_hash"]
            or saved["record_hash"] != p["record_hash"]
        ):
            raise ValueError("record_version_conflict")
    else:
        # New content is distinct from revalidating/publishing a saved draft.
        # Resume only after checking identity and concurrent publication.
        record = args["record"]
        if (
            not isinstance(record, dict)
            or record.get("product_id") != product_id
            or any(
                identity_key(record.get(k) or "") != identity_key(product[k])
                for k in ("category", "manufacturer", "model", "product_id")
            )
        ):
            raise ValueError("product_identity_conflict")
        if p["page_mode"] == "new" and args["full"]:
            raise ValueError("new_product_requires_body_wikitext")
        saved = await run_sync(checkpoint, "submit_record")
        if not saved:
            from app.products.record import normalize_record

            normalized = await run_sync(normalize_record, record)
            if not normalized["ok"]:
                return {**normalized, "saved": False, "outcome": "review"}
            snapshot = await run_sync(get_page_snapshot, p["page_title"], wiki_cookies=cookies)
            if (
                snapshot.exists != (p["page_mode"] == "edit")
                or snapshot.revision_id != p["base_revision_id"]
            ):
                return {"outcome": "review", "error_code": "wiki_revision_conflict"}
        if p["page_mode"] == "edit" and not args["full"].strip():
            raise ValueError("existing_product_requires_full_wikitext")
        await run_sync(_resume_private_draft, owner, p)
        await pulse()
        if not saved:
            saved = await run_sync(
                saving.save_record,
                owner,
                cookies,
                record,
                wiki_title=p["page_title"],
                expected_record_hash=p["record_hash"],
                idempotency_key=step_key,
                expected_wiki_revision_id=p["base_revision_id"],
            )
            if not saved.get("saved"):
                return saved
            await run_sync(checkpoint, "submit_record", saved)
        await pulse()
        draft = cached_draft
        if not draft:
            fields = dict(saved["infobox_fields"])
            from app.products.linking import current_infobox

            old_fields = current_infobox(p["existing_wikitext"], saved["template"])
            for image_param in ("사진", "대표사진", "대표 사진", "image", "photo", "썸네일"):
                if old_fields.get(image_param):
                    fields[image_param] = old_fields[image_param]
            photo_filename = args.get("photo_filename", "")
            param = None
            if photo_filename:
                try:
                    from app.integrations.mediawiki import (
                        find_representative_image_param,
                        get_template_data,
                    )
                    from app.integrations.mediawiki.fileinfo import verify_wiki_file

                    checked = await run_sync(verify_wiki_file, photo_filename)
                    if checked.get("status") == "verified":
                        candidate_param = await run_sync(
                            lambda: find_representative_image_param(
                                get_template_data(saved["template"])
                            )
                        )
                        if candidate_param and not fields.get(candidate_param):
                            param = candidate_param
                            fields[param] = checked["filename"]
                except (WikiApiError, RequestException, ConnectionError, TimeoutError) as exc:
                    logger.warning(
                        "Representative image verification unavailable (%s)", type(exc).__name__
                    )
                except Exception:
                    # Photos are optional; retain unexpected failures for diagnosis.
                    logger.exception("Unexpected representative image verification failure")
            full = args["full"]
            if p["page_mode"] == "edit" and full and param:
                import mwparserfromhell

                code = mwparserfromhell.parse(full)
                for node in code.filter_templates(recursive=False):
                    if str(node.name).strip().casefold() == saved["template"].casefold():
                        if not node.has(param) or not str(node.get(param).value).strip():
                            node.add(param, checked["filename"])
                        break
                full = str(code)
            draft = await run_sync(
                saving.save_draft,
                principal,
                cookies,
                page_title=p["page_title"],
                mode=p["page_mode"],
                template_name=saved["template"],
                fields=fields,
                body_wikitext=args["body"],
                full_wikitext=full,
                base_revision_id=p["base_revision_id"],
                product_id=product_id,
                record_hash=saved["record_hash"],
                idempotency_key=step_key,
                sources=record.get("sources", []),
                related=args["related"],
            )
            if not draft.get("saved"):
                return {**draft, "product_id": product_id, "record_hash": saved["record_hash"]}
            await run_sync(checkpoint, "submit_draft", draft)
    await pulse()
    stored_draft = await run_sync(store.get_draft, draft["draft_id"], owner)
    native_reference = None
    if p.get("draft_backend") == "mediawiki":
        from app.plugin import wiki_drafts

        native_reference = await run_sync(wiki_drafts.ensure, principal, cookies, p, stored_draft)
    if (
        stored_draft["policy_version"] != EDITORIAL_POLICY_VERSION
        or stored_draft["schema_version"] != PRODUCT_SCHEMA_VERSION
    ):
        draft = await run_sync(
            draft_management.revalidate,
            principal,
            draft["draft_id"],
            draft["content_hash"],
            cookies,
            idempotency_key=step_key + ":revalidate",
            product_id=product_id,
            record_hash=saved["record_hash"],
        )
        await run_sync(checkpoint, "submit_revalidated", draft)
        await pulse()
    completion = await run_sync(
        workflow.complete,
        owner,
        product_id,
        draft["draft_id"],
        saved["record_hash"],
        draft["content_hash"],
        source_review=args["sources"],
        reviews=args["reviews"],
        wiki_cookies=cookies,
    )
    if completion["outcome"] != "draft_reported":
        return completion
    if mode == "draft":
        item = await run_sync(
            work.finish, owner, p["item_id"], p["run_id"], "draft_reported", draft["draft_id"]
        )
        return {
            **completion,
            "item": item,
            **(
                {
                    "native_draft": native_reference,
                    "visibility": "public",
                    "draft_backend": "mediawiki",
                }
                if native_reference
                else {}
            ),
        }
    await pulse()
    published = await publication.publish(
        principal, draft["draft_id"], draft["content_hash"], cookies, host_action=True
    )
    if not published.get("published"):
        return {**published, "product_id": product_id, "record_hash": saved["record_hash"]}
    item = await run_sync(
        work.finish, owner, p["item_id"], p["run_id"], "published", draft["draft_id"]
    )
    return {
        **published,
        "item": item,
        "product_id": product_id,
        **(
            {"native_draft": native_reference, "visibility": "public", "draft_backend": "mediawiki"}
            if native_reference
            else {}
        ),
    }
