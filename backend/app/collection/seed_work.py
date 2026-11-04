"""Draft-only native Work execution over the existing work_items ledger.

No LLM, scheduling, browser automation, image upload or publication is performed here.
The uploaded manifest is client-supplied; its original XLSX bytes are not verified here.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from collections import Counter
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.collection.seed_contract import identity_key, validate_manifest
from app.core.config import settings
from app.plugin import store, workflow
from app.products.schema import CATEGORIES
from app.storage.pipeline import connect


class SeedProduct(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    seed_id: str = Field(max_length=100)
    source_row: int = Field(strict=True, ge=2, le=1_048_576)
    category: str
    manufacturer: str = Field(min_length=1, max_length=255)
    product_name: str = Field(min_length=1, max_length=255)
    model: str = Field(min_length=1, max_length=255)
    official_source_url: str = Field(default="", max_length=2048)
    wiki_match_title: str = Field(default="", max_length=255)
    queue_action: Literal["new_draft_candidate", "update_review"]

    @field_validator("category")
    @classmethod
    def category_known(cls, value):
        if value not in CATEGORIES:
            raise ValueError("unsupported_category")
        return value

    @field_validator("official_source_url")
    @classmethod
    def source_url(cls, value):
        if value:
            parsed = urlsplit(value)
            if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username:
                raise ValueError("invalid_source_url")
        return value


class SeedSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    sheet: Literal["Seed products"]


class SeedManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    source: SeedSource
    products: list[SeedProduct] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def allowlist(self):
        validate_manifest(self.model_dump())
        return self


def _clock(now):
    return time.time() if now is None else now


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _lease_seconds():
    return max(60, min(settings.WORK_LEASE_SEC, 3600))


def _public(row):
    result = dict(row)
    result.pop("lease_token_hash", None)
    result["detail"] = json.loads(result.pop("detail_json"))
    # Older rows can contain full Preview bodies, including copies in retry history.
    detail = result["detail"]
    if detail.get("result"):
        detail["result"] = _compact_result(detail["result"])
    for entry in detail.get("history", []):
        if entry.get("result"):
            entry["result"] = _compact_result(entry["result"])
    return result


def _compact_result(result):
    result = dict(result)
    if result.get("checkpoint"):
        result["checkpoint"] = {
            key: value
            for key, value in result["checkpoint"].items()
            if key
            in {
                "product_id",
                "draft_id",
                "record_hash",
                "content_hash",
                "outcome",
                "last_successful_step",
                "wiki_title",
                "wiki_revision_id",
                "policy_version",
                "schema_version",
                "claim_verification",
            }
        }
    return result


def _owned(conn, owner, item_id):
    row = conn.execute(
        "SELECT * FROM work_items WHERE item_id=? AND workflow='seed' AND seed_owner=?",
        (item_id, owner),
    ).fetchone()
    if not row:
        raise ValueError("seed_item_not_found")
    return row


def _token_matches(row, token):
    return bool(token and row["lease_token_hash"]) and secrets.compare_digest(
        row["lease_token_hash"], _hash(token)
    )


def _leased(row, owner, token, now):
    if (
        row["state"] != "researching"
        or row["lease_owner"] != owner
        or not _token_matches(row, token)
    ):
        raise ValueError("seed_lease_invalid; inspect current item state")
    if (row["lease_expires_at"] or 0) <= now:
        raise ValueError("seed_lease_expired; list items and inspect checkpoints before retry")


def _expire(conn, owner, batch_id, current):
    # Listing projects expiry without writing; start persists the same transition.
    conn.execute(
        "UPDATE work_items SET state='blocked', blocked_reason='lease_expired', "
        "last_error='inspect saved Record/Draft before explicit retry', lease_owner=NULL, "
        "lease_token_hash=NULL, updated_at=? WHERE workflow='seed' AND seed_owner=? "
        "AND seed_batch_id=? AND state='researching' AND lease_expires_at<=?",
        (current, owner, batch_id, current),
    )


def _progress(rows, current):
    counts = Counter()
    for row in rows:
        expired = row["state"] == "researching" and (row["lease_expires_at"] or 0) <= current
        counts["blocked" if expired else row["state"]] += 1
    return {
        "counts": dict(counts),
        "total": len(rows),
        "finished": not (counts["discovered"] or counts["researching"]),
    }


def _batch_rows(conn, owner, batch_id):
    return conn.execute(
        "SELECT * FROM work_items WHERE workflow='seed' AND seed_owner=? AND seed_batch_id=? "
        "ORDER BY json_extract(detail_json,'$.seed.source_row')",
        (owner, batch_id),
    ).fetchall()


def import_manifest(owner: str, manifest: SeedManifest) -> dict:
    manifest = SeedManifest.model_validate(manifest.model_dump())
    batch = "seed_" + manifest.source.sha256
    source = manifest.source.model_dump()
    now, inserted = time.time(), 0
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for p in manifest.products:
            key = f"seed:{_hash(owner)}:{manifest.source.sha256}:{p.source_row}"
            existing = conn.execute(
                "SELECT * FROM work_items WHERE product_key=?", (key,)
            ).fetchone()
            seed = p.model_dump()
            if existing:
                detail = json.loads(existing["detail_json"])
                if detail["seed"] != seed or detail["source"]["sha256"] != source["sha256"]:
                    raise ValueError("seed_manifest_conflict")
                continue
            conn.execute(
                "INSERT INTO work_items "
                "(item_id,product_key,state,detail_json,created_at,updated_at,workflow,seed_batch_id,seed_owner) "
                "VALUES (?,?,'discovered',?,?,?,'seed',?,?)",
                (
                    "work_" + uuid.uuid4().hex[:16],
                    key,
                    json.dumps({"seed": seed, "source": source}, ensure_ascii=False),
                    now,
                    now,
                    batch,
                    owner,
                ),
            )
            inserted += 1
        progress = _progress(_batch_rows(conn, owner, batch), now)
    return {
        "batch_id": batch,
        "imported": inserted,
        "reused": len(manifest.products) - inserted,
        "mode": "draft_only",
        "source_verification": "client_manifest",
        "owner": owner,
        **progress,
    }


def start(owner: str, batch_id: str, max_items: int = 3, *, now=None) -> dict:
    current = _clock(now)
    count = max(1, min(max_items, 3, settings.WORK_MAX_ITEMS_PER_RUN))
    items = []
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT 1 FROM work_items WHERE seed_owner=? AND seed_batch_id=? AND workflow='seed'",
            (owner, batch_id),
        ).fetchone()
        if not exists:
            raise ValueError("seed_batch_not_found; import the user-supplied manifest first")
        # Expiry never automatically replays a possibly successful write.
        _expire(conn, owner, batch_id, current)
        conn.execute(
            "UPDATE work_items SET state='blocked', blocked_reason='max_attempts', updated_at=? "
            "WHERE workflow='seed' AND seed_owner=? AND seed_batch_id=? "
            "AND state='discovered' AND attempts>=?",
            (current, owner, batch_id, settings.WORK_MAX_ATTEMPTS),
        )
        rows = conn.execute(
            "SELECT * FROM work_items WHERE workflow='seed' AND seed_owner=? AND seed_batch_id=? "
            "AND state='discovered' ORDER BY json_extract(detail_json,'$.seed.source_row'), item_id LIMIT ?",
            (owner, batch_id, count),
        ).fetchall()
        for row in rows:
            token = secrets.token_urlsafe(32)
            conn.execute(
                "UPDATE work_items SET state='researching', lease_owner=?, lease_token_hash=?, "
                "lease_expires_at=?, attempts=attempts+1, updated_at=? WHERE item_id=?",
                (owner, _hash(token), current + _lease_seconds(), current, row["item_id"]),
            )
            item = _public(_owned(conn, owner, row["item_id"]))
            item["lease_token"] = token
            items.append(item)
        progress = _progress(_batch_rows(conn, owner, batch_id), current)
    return {
        "batch_id": batch_id,
        "mode": "draft_only",
        "lease_seconds": _lease_seconds(),
        "items": items,
        "server_time": current,
        **progress,
    }


def list_items(owner: str, batch_id: str, limit: int = 50, offset: int = 0, *, now=None) -> dict:
    current = _clock(now)
    with connect() as conn:
        rows = _batch_rows(conn, owner, batch_id)
    if not rows:
        raise ValueError("seed_batch_not_found")
    items = []
    for row in rows[offset : offset + limit]:
        item = _public(row)
        if row["state"] == "researching" and (row["lease_expires_at"] or 0) <= current:
            item.update(
                state="blocked",
                blocked_reason="lease_expired",
                lease_owner=None,
                last_error="inspect saved Record/Draft before explicit retry",
            )
        items.append(item)
    return {
        "batch_id": batch_id,
        "mode": "draft_only",
        **_progress(rows, current),
        "items": items,
        "next_offset": offset + limit if offset + limit < len(rows) else None,
    }


def renew(owner, item_id, lease_token, *, now=None):
    current = _clock(now)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _owned(conn, owner, item_id)
        _leased(row, owner, lease_token, current)
        expires = current + _lease_seconds()
        conn.execute(
            "UPDATE work_items SET lease_expires_at=?, updated_at=? WHERE item_id=?",
            (expires, current, item_id),
        )
    return {"item_id": item_id, "lease_expires_at": expires, "renewed": True}


def _identity_matches(record, seed):
    names = [record.get("model"), record.get("model_number"), *record.get("aliases", [])]
    revision = identity_key(record.get("hardware_revision"))
    variant = identity_key(record.get("variant"))
    identities = set()
    for name in names:
        if not isinstance(name, str) or not (key := identity_key(name)):
            continue
        # A revisionless seed must not silently select a specific hardware revision.
        key = key if not revision or key.endswith(revision) else key + revision
        identities.add(key)
        if variant:
            identities.add(key + variant)
    return (
        record.get("category") == seed["category"]
        and identity_key(record.get("manufacturer")) == identity_key(seed["manufacturer"])
        and bool(identity_key(seed["model"]))
        and identity_key(seed["model"]) in identities
    )


def _title_matches(title, seed):
    expected = seed["wiki_match_title"].replace("_", " ").strip()
    return not expected or expected == (title or "").replace("_", " ").strip()


def _recheck_wiki(checkpoint, wiki_cookies):
    completion = checkpoint["completion"]
    preview = checkpoint.get("preview")
    title = preview["page_title"] if preview else completion["wiki_title"]
    revision = preview["current_revision_id"] if preview else completion["wiki_revision_id"]
    current = workflow.draft_service.get_page_snapshot(title, wiki_cookies=wiki_cookies)
    if current.revision_id != revision or current.exists != (revision is not None):
        raise ValueError("seed_wiki_revision_conflict; compare current wiki again")
    return {
        "wiki_title": title,
        "wiki_revision_id": revision,
        "wiki_observed_at": time.time(),
        "verification_scope": "wiki_snapshot",
    }


def _matches_any_seed(conn, owner, record_data):
    rows = conn.execute(
        "SELECT detail_json FROM work_items WHERE workflow='seed' AND seed_owner=?", (owner,)
    ).fetchall()
    return any(
        _identity_matches(record_data, json.loads(row["detail_json"])["seed"]) for row in rows
    )


def is_seed_product(owner, product_id):
    """True when the saved Record belongs to one of this account's Excel seed rows."""
    with connect() as conn:
        record = conn.execute(
            "SELECT record_json FROM product_records WHERE owner=? AND product_id=?",
            (owner, product_id),
        ).fetchone()
        return bool(record) and _matches_any_seed(conn, owner, json.loads(record["record_json"]))


def is_seed_draft(draft):
    """Seed drafts need separate publication consent; generic scheduled grants do not cover them."""
    with connect() as conn:
        record = conn.execute(
            "SELECT r.record_json FROM draft_products p JOIN product_records r "
            "ON r.owner=p.owner AND r.product_id=p.product_id WHERE p.owner=? AND p.draft_id=?",
            (draft["owner"], draft["draft_id"]),
        ).fetchone()
        return bool(record) and _matches_any_seed(
            conn, draft["owner"], json.loads(record["record_json"])
        )


def complete(
    owner,
    item_id,
    lease_token,
    outcome,
    product_id="",
    draft_id="",
    reason="",
    *,
    wiki_cookies=None,
    now=None,
):
    current = _clock(now)
    if outcome not in {"draft_reported", "done", "review", "blocked"}:
        raise ValueError("invalid_seed_outcome")
    if not reason.strip() or len(reason) > 2000:
        raise ValueError("seed_result_reason_required")
    payload = dict(outcome=outcome, product_id=product_id, draft_id=draft_id, reason=reason)
    fingerprint = _hash(json.dumps(payload, sort_keys=True, ensure_ascii=False))
    with connect() as conn:
        row = _owned(conn, owner, item_id)
        detail = json.loads(row["detail_json"])
        if _token_matches(row, lease_token) and detail.get("finish_fingerprint") == fingerprint:
            return {"accepted": True, "already": True, "item": _public(row)}
        _leased(row, owner, lease_token, current)

    checkpoint = None
    if outcome in {"draft_reported", "done"}:
        if not product_id:
            raise ValueError("seed_checkpoint_required")
        if outcome == "done" and draft_id:
            raise ValueError("seed_done_must_not_include_draft")
        checkpoint = workflow.status(owner, product_id, wiki_cookies=wiki_cookies, draft_only=True)
        if checkpoint.get("outcome") != outcome or (
            outcome == "draft_reported" and (not draft_id or checkpoint.get("draft_id") != draft_id)
        ):
            raise ValueError("seed_checkpoint_not_complete; get_product_draft_status")
    elif draft_id and not product_id:
        raise ValueError("seed_product_id_required_for_draft")

    observation = _recheck_wiki(checkpoint, wiki_cookies) if checkpoint else {}

    # Network Preview above holds no DB lock. Recheck token and saved hashes atomically.
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _owned(conn, owner, item_id)
        detail = json.loads(row["detail_json"])
        if _token_matches(row, lease_token) and detail.get("finish_fingerprint") == fingerprint:
            return {"accepted": True, "already": True, "item": _public(row)}
        _leased(row, owner, lease_token, _clock(now))
        if product_id:
            record = conn.execute(
                "SELECT * FROM product_records WHERE owner=? AND product_id=?", (owner, product_id)
            ).fetchone()
            if not record:
                raise ValueError("seed_product_record_missing")
            record_data = json.loads(record["record_json"])
            current_hash = store.product_record_hash(
                record_data,
                record["wiki_title"],
                record["wiki_revision_id"],
                record["infobox_hash"],
            )
            if (
                not _identity_matches(record_data, detail["seed"])
                or not _title_matches(record["wiki_title"], detail["seed"])
                or (checkpoint and current_hash != checkpoint["record_hash"])
            ):
                raise ValueError("seed_identity_or_record_conflict")
            if checkpoint:
                expected_mode = (
                    "edit" if detail["seed"]["queue_action"] == "update_review" else "new"
                )
                if outcome == "done" and expected_mode != "edit":
                    raise ValueError("seed_queue_action_conflict; review the existing-page match")
        if draft_id:
            draft = conn.execute(
                "SELECT d.*,p.product_id,p.record_hash FROM drafts d JOIN draft_products p "
                "ON p.draft_id=d.draft_id AND p.owner=d.owner WHERE d.owner=? AND d.draft_id=?",
                (owner, draft_id),
            ).fetchone()
            if not draft or draft["product_id"] != product_id:
                raise ValueError("seed_draft_product_mismatch")
            if not _title_matches(draft["page_title"], detail["seed"]):
                raise ValueError("seed_draft_title_conflict")
            if checkpoint and (
                draft["record_hash"] != checkpoint["record_hash"]
                or draft["content_hash"] != checkpoint["completion"]["content_hash"]
            ):
                raise ValueError("seed_checkpoint_hash_conflict")
            if checkpoint and (
                draft["mode"] != expected_mode or draft["status"] in {"published", "publishing"}
            ):
                raise ValueError("seed_queue_action_or_draft_state_conflict")
        if checkpoint:
            if (
                outcome == "done"
                and conn.execute(
                    "SELECT 1 FROM drafts d JOIN draft_products p ON p.owner=d.owner AND p.draft_id=d.draft_id "
                    "WHERE p.owner=? AND p.product_id=? AND p.record_hash=? AND d.status!='published' "
                    "AND NOT EXISTS (SELECT 1 FROM draft_versions v WHERE v.parent_draft_id=d.draft_id)",
                    (owner, product_id, checkpoint["record_hash"]),
                ).fetchone()
            ):
                raise ValueError(
                    "seed_pending_draft; inspect saved drafts before no-change completion"
                )
            table, key, value = (
                ("draft_completions", "draft_id", draft_id)
                if draft_id
                else ("product_completions", "product_id", product_id)
            )
            saved_completion = conn.execute(
                f"SELECT result_json FROM {table} WHERE owner=? AND {key}=?", (owner, value)
            ).fetchone()
            if (
                not saved_completion
                or json.loads(saved_completion["result_json"]) != checkpoint["completion"]
            ):
                raise ValueError("seed_checkpoint_changed; read product status again")
        result = {**payload, **observation, "verified_at": _clock(now)}
        if checkpoint:
            result.update(
                record_hash=checkpoint["record_hash"],
                last_successful_step=checkpoint["last_successful_step"],
                checkpoint=_compact_result({"checkpoint": checkpoint["completion"]})["checkpoint"],
                server_source_verified=False,
            )
        detail.update(result=result, finish_fingerprint=fingerprint)
        state = {"draft_reported": "validated", "done": "done"}.get(outcome, "blocked")
        conn.execute(
            "UPDATE work_items SET state=?, draft_id=?, detail_json=?, lease_owner=NULL, "
            "lease_expires_at=NULL, blocked_reason=?, last_error=?, updated_at=? WHERE item_id=?",
            (
                state,
                draft_id or None,
                json.dumps(detail, ensure_ascii=False),
                outcome if state == "blocked" else None,
                reason if state == "blocked" else None,
                _clock(now),
                item_id,
            ),
        )
        result_row = _public(_owned(conn, owner, item_id))
    return {"accepted": True, "already": False, "item": result_row}


def _retry_row(conn, owner, item_id, expected_updated_at, current):
    row = _owned(conn, owner, item_id)
    expired = row["state"] == "researching" and (row["lease_expires_at"] or 0) <= current
    if (row["state"] != "blocked" and not expired) or row["updated_at"] != expected_updated_at:
        raise ValueError("seed_retry_state_conflict")
    if row["attempts"] >= settings.WORK_MAX_ATTEMPTS:
        raise ValueError("seed_max_attempts; inspect the item before changing the run limit")
    return row


def retry_summary(owner, item_id, expected_updated_at):
    with connect() as conn:
        row = _retry_row(conn, owner, item_id, expected_updated_at, time.time())
        return _public(row)


def _resume_checkpoint(conn, row, detail):
    saved = detail.get("result") or detail.get("resume") or {}
    product_id, draft_id = saved.get("product_id"), row["draft_id"] or saved.get("draft_id")
    if not product_id:
        return None
    record = conn.execute(
        "SELECT * FROM product_records WHERE owner=? AND product_id=?",
        (row["seed_owner"], product_id),
    ).fetchone()
    if (
        not record
        or not _identity_matches(json.loads(record["record_json"]), detail["seed"])
        or not _title_matches(record["wiki_title"], detail["seed"])
    ):
        return None
    if draft_id:
        draft = conn.execute(
            "SELECT d.page_title FROM drafts d JOIN draft_products p ON p.draft_id=d.draft_id "
            "AND p.owner=d.owner WHERE d.owner=? AND d.draft_id=? AND p.product_id=?",
            (row["seed_owner"], draft_id, product_id),
        ).fetchone()
        if not draft or not _title_matches(draft["page_title"], detail["seed"]):
            draft_id = ""
    return {"product_id": product_id, "draft_id": draft_id or ""}


def retry(owner, item_id, expected_updated_at, confirmed_reviewed=False, reason=""):
    if confirmed_reviewed is not True or not reason.strip() or len(reason) > 2000:
        raise ValueError("explicit_checkpoint_review_required")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _retry_row(conn, owner, item_id, expected_updated_at, time.time())
        detail = json.loads(row["detail_json"])
        resume = _resume_checkpoint(conn, row, detail)
        history = detail.setdefault("history", [])
        history.append(
            {
                "result": _compact_result(detail.pop("result")) if detail.get("result") else None,
                "reason": row["blocked_reason"] or "lease_expired",
                "updated_at": row["updated_at"],
                "review": reason,
            }
        )
        detail.pop("finish_fingerprint", None)
        detail["resume"] = resume
        conn.execute(
            "UPDATE work_items SET state='discovered', lease_owner=NULL, lease_expires_at=NULL, "
            "lease_token_hash=NULL, blocked_reason=NULL,last_error=NULL,draft_id=?,detail_json=?,updated_at=? "
            "WHERE item_id=?",
            (
                resume["draft_id"] or None if resume else None,
                json.dumps(detail, ensure_ascii=False),
                time.time(),
                item_id,
            ),
        )
    return {
        "item_id": item_id,
        "requeued": True,
        "resume_from_saved_checkpoint": bool(resume),
        "resume": resume,
    }
