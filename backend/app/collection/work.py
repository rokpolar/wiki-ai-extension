"""Durable Work runs. No browser automation, model calls, or wiki writes."""

import hashlib
import json
import time
import uuid

from app.collection import queue
from app.core.config import settings
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.plugin import identity_aliases, store
from app.products.normalize import identity_key
from app.storage.pipeline import connect

CONTRACT_VERSION = "2026-10-24.1"
SETTLED = {"published", "done", "awaiting_approval", "blocked"}


def start(owner, request_key, limit=1, product_keys=None):
    """Retrying one request key returns the original run, never claims more products."""
    if not request_key.strip() or len(request_key) > 160:
        raise queue.QueueError("1~160자의 고유 run_key가 필요합니다.")
    now = time.time()
    count = max(1, min(limit, settings.WORK_MAX_ITEMS_PER_RUN))
    if product_keys is not None and not 1 <= len(product_keys) <= 500:
        raise queue.QueueError("product_keys는 1~500개의 명시적 제품 키여야 합니다.")
    parameters = json.dumps(
        {
            "count": count,
            "product_keys": sorted(set(product_keys)) if product_keys is not None else None,
        }
    )
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        run = conn.execute(
            "SELECT * FROM work_runs WHERE owner=? AND request_key=?", (owner, request_key)
        ).fetchone()
        if run:
            if run["parameters_json"] != parameters:
                raise queue.QueueError("같은 run_key의 처리 범위나 개수를 바꿀 수 없습니다.")
            ids = json.loads(run["item_ids_json"])
            items = [
                queue._row(
                    conn.execute("SELECT * FROM work_items WHERE item_id=?", (i,)).fetchone()
                )
                for i in ids
            ]
            return {"run_id": run["run_id"], "reused": True, "items": items}
        run_id = "run_" + uuid.uuid4().hex
        scope = (
            " AND product_key IN (" + ",".join("?" for _ in product_keys) + ")"
            if product_keys is not None
            else ""
        )
        conn.execute(
            "UPDATE work_items SET state='blocked',blocked_reason='max_attempts',"
            "lease_owner=NULL,lease_expires_at=NULL,updated_at=? "
            "WHERE workflow='gallery' AND state NOT IN ('published','done','awaiting_approval','blocked') "
            "AND (owner IS NULL OR owner=?) AND (lease_owner IS NULL OR lease_expires_at<=?) "
            "AND attempts>=?" + scope,
            (now, owner, now, settings.WORK_MAX_ATTEMPTS, *(product_keys or [])),
        )
        rows = conn.execute(
            "SELECT * FROM work_items WHERE workflow='gallery' "
            "AND state NOT IN ('published','done','awaiting_approval','blocked') "
            "AND (owner IS NULL OR owner=?) AND (lease_owner IS NULL OR lease_expires_at<=?) "
            + scope
            + " ORDER BY created_at,item_id LIMIT ?",
            (owner, now, *(product_keys or []), count),
        ).fetchall()
        ids = []
        for row in rows:
            if row["attempts"] >= settings.WORK_MAX_ATTEMPTS:
                conn.execute(
                    "UPDATE work_items SET state='blocked',blocked_reason='max_attempts',"
                    "lease_owner=NULL,lease_expires_at=NULL,updated_at=? WHERE item_id=?",
                    (now, row["item_id"]),
                )
                continue
            conn.execute(
                "UPDATE work_items SET owner=?,run_id=?,lease_owner=?,lease_expires_at=?,"
                "attempts=attempts+1,updated_at=? WHERE item_id=?",
                (owner, run_id, owner, now + settings.WORK_LEASE_SEC, now, row["item_id"]),
            )
            ids.append(row["item_id"])
        conn.execute(
            "INSERT INTO work_runs(run_id,owner,request_key,item_ids_json,parameters_json,created_at) VALUES (?,?,?,?,?,?)",
            (run_id, owner, request_key, json.dumps(ids), parameters, now),
        )
        items = [
            queue._row(conn.execute("SELECT * FROM work_items WHERE item_id=?", (i,)).fetchone())
            for i in ids
        ]
    return {"run_id": run_id, "reused": False, "items": items}


def require_item(conn, owner, item_id, run_id, *, active=True):
    row = conn.execute("SELECT * FROM work_items WHERE item_id=?", (item_id,)).fetchone()
    if not row or row["owner"] != owner or not run_id or row["run_id"] != run_id:
        raise queue.QueueError("이 계정과 Work 실행에 배정된 작업이 아닙니다.")
    if active and (
        row["state"] in SETTLED
        or row["lease_owner"] != owner
        or (row["lease_expires_at"] or 0) <= time.time()
    ):
        raise queue.QueueError(
            "작업 lease가 만료되었거나 이미 완료되었습니다. 상태를 먼저 확인하세요."
        )
    return row


def context(owner, item_id, run_id):
    with connect() as conn:
        row = require_item(conn, owner, item_id, run_id, active=False)
        item = queue._row(row)
        attempts = conn.execute(
            "SELECT attempt_id,status,error_code FROM draft_publish_attempts "
            "WHERE draft_id=? ORDER BY created_at DESC LIMIT 1",
            (row["draft_id"],),
        ).fetchone()
    draft = store.get_draft(row["draft_id"], owner) if row["draft_id"] else None
    return {
        "item": item,
        "next_states": _next_states(row),
        "lease_active": row["state"] not in SETTLED
        and row["lease_owner"] == owner
        and (row["lease_expires_at"] or 0) > time.time(),
        "draft": draft,
        "product_link": store.draft_product(row["draft_id"], owner) if draft else None,
        "completion": store.get_completion(row["draft_id"], owner) if draft else None,
        "publication": _publication(owner, row["draft_id"]),
        "publish_attempt": dict(attempts) if attempts else None,
    }


def _publication(owner, draft_id):
    publication = store.get_publication(draft_id) if draft_id else None
    return publication if publication and publication["owner"] == owner else None


def _next_states(row):
    targets = queue.TRANSITIONS[row["state"]]
    if row["run_id"]:
        targets = targets - {"published", "done", "awaiting_approval"}
    return sorted(targets)


def allowed_next_states(owner, item_id, run_id=""):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM work_items WHERE item_id=? AND owner=?", (item_id, owner)
        ).fetchone()
        if not row or (row["run_id"] or "") != run_id:
            return []
        return _next_states(row)


def renew(owner, item_id, run_id):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_item(conn, owner, item_id, run_id)
        expires = time.time() + settings.WORK_LEASE_SEC
        conn.execute("UPDATE work_items SET lease_expires_at=? WHERE item_id=?", (expires, item_id))
    return {"renewed": True, "item_id": item_id, "lease_expires_at": expires}


def prepared(owner, item_id, run_id):
    """Resolved product identity makes a claimed item eligible without client transitions."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = require_item(conn, owner, item_id, run_id)
        state = "eligible" if row["state"] in {"discovered", "unresolved"} else row["state"]
        conn.execute(
            "UPDATE work_items SET state=?,lease_expires_at=?,updated_at=? WHERE item_id=?",
            (state, time.time() + settings.WORK_LEASE_SEC, time.time(), item_id),
        )


def saved(owner, product_id, draft_id="", *, validated=False):
    """Derive active queue progress from successful domain saves, never client state names."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ids = identity_aliases.lineage_ids(conn, owner, product_id)
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            "SELECT * FROM work_items WHERE owner=? AND product_key IN (" + marks + ")",
            (owner, *ids),
        ).fetchall()
        if len(rows) > 1:
            raise queue.QueueError("같은 제품의 Work 작업이 여러 개입니다. 기존 작업을 검토하세요.")
        row = rows[0] if rows else None
        if not row or row["state"] in SETTLED or row["lease_owner"] != owner:
            return
        if (row["lease_expires_at"] or 0) <= time.time():
            return  # An unrelated legacy save cannot revive an expired Work run.
        if draft_id:
            queue._require_matching_draft(conn, draft_id, owner, product_id)
        state = "validated" if validated else "drafted" if draft_id else "sourced"
        # A retried Record save must not detach an already-current Draft.
        if not draft_id and row["draft_id"]:
            link = conn.execute(
                "SELECT record_hash FROM draft_products WHERE draft_id=? AND owner=?",
                (row["draft_id"], owner),
            ).fetchone()
            record = conn.execute(
                "SELECT * FROM product_records WHERE product_id=? AND owner=?",
                (product_id, owner),
            ).fetchone()
            if link and record and link["record_hash"] == store._stored_hash(record):
                state, draft_id = row["state"], row["draft_id"]
        conn.execute(
            "UPDATE work_items SET state=?,draft_id=?,lease_expires_at=?,updated_at=? WHERE item_id=?",
            (
                state,
                draft_id or None,
                time.time() + settings.WORK_LEASE_SEC,
                time.time(),
                row["item_id"],
            ),
        )


def finish(owner, item_id, run_id, outcome, draft_id="", product_id=""):
    """Only stored completion/publication evidence can settle a successful Work item."""
    states = {"draft_reported": "awaiting_approval", "published": "published", "done": "done"}
    if outcome not in states:
        raise queue.QueueError("outcome은 draft_reported, published, done 중 하나여야 합니다.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = require_item(conn, owner, item_id, run_id, active=False)
        target = states[outcome]
        if row["state"] == target and (not draft_id or row["draft_id"] == draft_id):
            return queue._row(row)
        # Reconciling an already-confirmed wiki write is safe after lease expiry;
        # the exact owner/run and publication evidence are still mandatory.
        unchanged_revalidation = False
        if outcome == "draft_reported" and row["state"] == "awaiting_approval" and draft_id:
            child = conn.execute(
                "SELECT 1 FROM draft_versions v JOIN drafts c ON c.draft_id=v.draft_id "
                "JOIN drafts p ON p.draft_id=v.parent_draft_id WHERE c.draft_id=? AND p.draft_id=? "
                "AND c.owner=? AND p.owner=? AND c.content_hash=p.content_hash AND c.wikitext=p.wikitext",
                (draft_id, row["draft_id"], owner, owner),
            ).fetchone()
            unchanged_revalidation = bool(child)
        if outcome != "published" and not unchanged_revalidation:
            require_item(conn, owner, item_id, run_id)
        draft_id = draft_id or row["draft_id"] or ""
        if outcome == "done":
            found = conn.execute(
                "SELECT result_json FROM product_completions WHERE owner=? AND product_id=?",
                (owner, product_id),
            ).fetchone()
            result = json.loads(found["result_json"]) if found else {}
            title_key = row["product_key"].replace("_", " ")
            if not identity_aliases.same_product(
                conn, owner, row["product_key"], product_id
            ) and title_key != "wiki:" + result.get("wiki_title", "").replace("_", " "):
                raise queue.QueueError("완료한 제품이 Work 작업과 다릅니다.")
        else:
            queue._require_matching_draft(
                conn, draft_id, owner, row["product_key"], published=outcome == "published"
            )
            if outcome == "published":
                result = None
            else:
                found = conn.execute(
                    "SELECT result_json FROM draft_completions WHERE draft_id=? AND owner=?",
                    (draft_id, owner),
                ).fetchone()
                result = json.loads(found["result_json"]) if found else {}
                draft = conn.execute(
                    "SELECT * FROM drafts WHERE draft_id=?", (draft_id,)
                ).fetchone()
                if (
                    draft["status"] != "preview_verified"
                    or result.get("content_hash") != draft["content_hash"]
                    or hashlib.sha256(draft["wikitext"].strip().encode()).hexdigest()
                    != draft["content_hash"]
                ):
                    raise queue.QueueError("최신 Draft의 Preview 완료 기록이 필요합니다.")
        if result is not None:
            if (
                result.get("outcome") != outcome
                or result.get("policy_version") != EDITORIAL_POLICY_VERSION
                or result.get("schema_version") != PRODUCT_SCHEMA_VERSION
            ):
                raise queue.QueueError("현재 계약의 실제 완료 기록이 필요합니다.")
            current = conn.execute(
                "SELECT * FROM product_records WHERE owner=? AND product_id=?",
                (owner, result.get("product_id", "")),
            ).fetchone()
            if not current or store._stored_hash(current) != result.get("record_hash"):
                raise queue.QueueError("완료 후 Product Record가 바뀌었습니다. 다시 검증하세요.")
        conn.execute(
            "UPDATE work_items SET state=?,draft_id=?,lease_owner=NULL,lease_expires_at=NULL,"
            "updated_at=? WHERE item_id=?",
            (target, draft_id or None, time.time(), item_id),
        )
        return queue._row(
            conn.execute("SELECT * FROM work_items WHERE item_id=?", (item_id,)).fetchone()
        )


def import_products(owner, products):
    """Explicit product list only. Stable keys make reimport preserve existing progress."""
    from app.products.schema import CATEGORIES

    prepared = []
    for product in products:
        category = product.get("category", "")
        maker, model = product.get("manufacturer", "").strip(), product.get("model", "").strip()
        if category not in CATEGORIES or not identity_key(maker) or not identity_key(model):
            raise queue.QueueError("category, manufacturer, model을 확인하세요.")
        key = f"{category}:{identity_key(maker)}:{identity_key(model)}"
        prepared.append((key, {"product": {**product, "product_id": key}}))
    if not owner.strip() or not 1 <= len(prepared) <= 500:
        raise queue.QueueError("계정과 1~500개 제품이 필요합니다.")
    # Validate all rows and ownership before any inserts; import is all-or-nothing.
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        known_ids = {}
        for row in conn.execute(
            "SELECT product_id,record_json FROM product_records WHERE owner=?", (owner,)
        ):
            record = json.loads(row["record_json"])
            if not isinstance(record, dict) or not all(
                isinstance(record.get(k), str) for k in ("category", "manufacturer", "model")
            ):
                continue
            identity = (
                record["category"],
                identity_key(record["manufacturer"]),
                identity_key(record["model"]),
            )
            known_ids.setdefault(identity, []).append(row["product_id"])
        result = []
        for key, detail in prepared:
            product = detail["product"]
            identity = (
                product["category"],
                identity_key(product["manufacturer"]),
                identity_key(product["model"]),
            )
            matches = known_ids.get(identity, [])
            if len(matches) > 1:
                raise queue.QueueError(
                    "같은 제품의 Record가 여러 개입니다. 먼저 canonical product_id를 확인하세요."
                )
            if matches:
                key = matches[0]
                detail["product"]["product_id"] = key
            existing = conn.execute(
                "SELECT * FROM work_items WHERE product_key=?", (key,)
            ).fetchone()
            if existing and existing["owner"] not in (None, owner):
                raise queue.QueueError("다른 계정에 배정된 제품이 포함되어 있습니다.")
            if not existing:
                now = time.time()
                conn.execute(
                    "INSERT INTO work_items(item_id,product_key,state,owner,detail_json,created_at,updated_at) "
                    "VALUES (?,?,'discovered',?,?,?,?)",
                    (
                        "work_" + uuid.uuid4().hex[:16],
                        key,
                        owner,
                        json.dumps(detail, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
            elif existing["owner"] is None:
                conn.execute(
                    "UPDATE work_items SET owner=? WHERE item_id=?", (owner, existing["item_id"])
                )
            row = conn.execute("SELECT * FROM work_items WHERE product_key=?", (key,)).fetchone()
            result.append(
                {
                    "item_id": row["item_id"],
                    "product_key": key,
                    "state": row["state"],
                    "created": existing is None,
                }
            )
    return {"items": result, "created_count": sum(i["created"] for i in result)}
