"""Work용 작업 큐 (SQLite 원장).

한 제품에 작업 하나만 둔다. lease를 가진 사용자만 상태를 바꿀 수 있다.
published로는 게시 원장(publications)에 실제 기록이 있을 때만 옮긴다. 큐가 직접 게시하지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid

from app.core.config import settings
from app.products.normalize import normalize_sku
from app.storage.pipeline import connect

STATES = (
    "discovered",
    "unresolved",
    "eligible",
    "sourced",
    "drafted",
    "validated",
    "awaiting_approval",
    "published",
    "done",
    "blocked",
)
TRANSITIONS = {
    "discovered": {"unresolved", "eligible", "blocked"},
    "unresolved": {"eligible", "blocked"},
    "eligible": {"sourced", "unresolved", "blocked"},
    "sourced": {"drafted", "blocked"},
    "drafted": {"validated", "sourced", "blocked"},
    "validated": {"awaiting_approval", "published", "drafted", "blocked"},
    "awaiting_approval": {"published", "validated", "blocked"},
    "blocked": {"discovered", "unresolved", "eligible"},
    "published": set(),
    "done": set(),
}
BLOCK_REASONS = (
    "oauth_expired",
    "photo_approval_pending",
    "tool_definition_mismatch",
    "source_blocked",
    "edit_conflict",
    "manual_edit_detected",
    "ambiguous_product",
    "max_attempts",
)


class QueueError(ValueError):
    pass


def _matches_product(conn, key, draft):
    if key.startswith("wiki:"):
        return key[5:].replace("_", " ").strip() == draft["page_title"].replace("_", " ").strip()
    if key.startswith("ambiguous:") or not draft["record_hash"]:
        return False
    from app.plugin import identity_aliases

    if identity_aliases.same_product(conn, draft["owner"], key, draft["product_id"]):
        return True
    if not key.startswith("sku:") or not key[4:].strip():
        return False
    # Match the published Record version, not a later edit of the same product.
    history = conn.execute(
        "SELECT snapshot_json FROM product_record_history WHERE owner=? AND product_id=? AND record_hash=?",
        (draft["owner"], draft["product_id"], draft["record_hash"]),
    ).fetchone()
    if not history:
        return False
    try:
        record = json.loads(json.loads(history["snapshot_json"])["record_json"])
        numbers = [record.get("model_number"), *[sku.get("sku") for sku in record.get("skus", [])]]
        return normalize_sku(key[4:]) in {
            normalize_sku(value) for value in numbers if isinstance(value, str) and value.strip()
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def _require_matching_draft(conn, draft_id, owner, product_key, *, published=False):
    draft = conn.execute(
        "SELECT d.*,l.product_id,l.record_hash FROM drafts d LEFT JOIN draft_products l "
        "ON l.draft_id=d.draft_id AND l.owner=d.owner WHERE d.draft_id=? AND d.owner=?",
        (draft_id, owner),
    ).fetchone()
    if not draft or not _matches_product(conn, product_key, draft):
        raise QueueError("작업과 연결할 수 없는 Draft입니다. 게시 원장의 계정·제품을 확인하세요.")
    if not published:
        return
    publication = conn.execute(
        "SELECT * FROM publications WHERE draft_id=? AND owner=?", (draft_id, owner)
    ).fetchone()
    if (
        not publication
        or not isinstance(publication["revision_id"], int)
        or publication["revision_id"] <= 0
        or publication["content_hash"] != draft["content_hash"]
        or hashlib.sha256(draft["wikitext"].strip().encode()).hexdigest() != draft["content_hash"]
        or publication["page_title"] != draft["page_title"]
        or draft["status"] != "published"
        or draft["published_revision_id"] != publication["revision_id"]
    ):
        raise QueueError(
            "게시 원장에 일치하는 실제 revision이 없습니다. 먼저 게시 결과를 확인하세요."
        )


def enqueue(
    product_key: str, detail: dict | None = None, state: str = "discovered", *, owner=None
) -> dict:
    now = time.time()
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO work_items (item_id, product_key, state, detail_json, created_at, updated_at, owner) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                f"work_{uuid.uuid4().hex[:16]}",
                product_key,
                state,
                json.dumps(detail or {}, ensure_ascii=False),
                now,
                now,
                owner,
            ),
        )
        row = conn.execute(
            "SELECT * FROM work_items WHERE product_key = ?", (product_key,)
        ).fetchone()
    return _row(row)


def _row(row) -> dict:
    data = dict(row)
    data.pop("lease_token_hash", None)
    detail = json.loads(data.pop("detail_json"))
    data["detail"] = {
        key: value
        for key, value in detail.items()
        if key
        not in {
            "distinct_posts",
            "build_posts",
            "wiki_gap",
            "score",
            "match_kind",
            "gallery_id",
            "gallery_name",
            "posts",
            "mentions",
            "raw_text",
        }
    }
    return data


def lease(owner: str, limit: int | None = None, *, now: float | None = None) -> list[dict]:
    """실행 하나가 처리할 작업을 잡는다. 기본 3개. 다른 사람이 lease한 작업은 만료 전까지 건드리지 않는다."""
    count = max(1, min(limit or settings.WORK_MAX_ITEMS_PER_RUN, settings.WORK_MAX_ITEMS_PER_RUN))
    current = now or time.time()
    picked = []
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "SELECT * FROM work_items WHERE workflow = 'gallery' AND state NOT IN ('published', 'blocked', 'done', 'awaiting_approval') "
            "AND (owner IS NULL OR owner = ?) AND run_id IS NULL "
            "AND (lease_owner IS NULL OR lease_expires_at < ? OR lease_owner = ?) "
            "ORDER BY updated_at LIMIT ?",
            (owner, current, owner, count),
        ).fetchall()
        for row in rows:
            cursor = conn.execute(
                "UPDATE work_items SET lease_owner = ?, owner = ?, lease_expires_at = ?, attempts = attempts + 1, "
                "updated_at = ? WHERE item_id = ? AND (lease_owner IS NULL OR lease_expires_at < ? OR lease_owner = ?)",
                (
                    owner,
                    owner,
                    current + settings.WORK_LEASE_SEC,
                    current,
                    row["item_id"],
                    current,
                    owner,
                ),
            )
            if cursor.rowcount:
                picked.append(row["item_id"])
        result = []
        for item_id in picked:
            row = conn.execute("SELECT * FROM work_items WHERE item_id = ?", (item_id,)).fetchone()
            if row["attempts"] > settings.WORK_MAX_ATTEMPTS:
                conn.execute(
                    "UPDATE work_items SET state = 'blocked', blocked_reason = 'max_attempts', lease_owner = NULL "
                    "WHERE item_id = ?",
                    (item_id,),
                )
                continue
            result.append(_row(row))
    return result


def transition(
    item_id: str,
    owner: str,
    to_state: str,
    *,
    draft_id: str | None = None,
    blocked_reason: str | None = None,
    error: str | None = None,
    now: float | None = None,
    run_id: str = "",
) -> dict:
    current = now or time.time()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM work_items WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise QueueError("작업이 없습니다.")
        if row["workflow"] != "gallery":
            raise QueueError("Seed 작업은 이 도구로 처리할 수 없습니다.")
        if row["run_id"] and row["run_id"] != run_id:
            raise QueueError("다른 Work 실행의 작업입니다.")
        if row["run_id"] and to_state in {"published", "awaiting_approval", "done"}:
            raise QueueError("Work 완료는 submit_product로 실제 완료 기록을 확인해야 합니다.")
        if row["lease_owner"] != owner or (row["lease_expires_at"] or 0) < current:
            raise QueueError("이 작업의 lease가 없습니다. prepare_product로 다시 잡으세요.")
        if to_state not in TRANSITIONS[row["state"]]:
            raise QueueError(f"{row['state']}에서 {to_state}로 옮길 수 없습니다.")
        if to_state == "blocked" and blocked_reason not in BLOCK_REASONS:
            raise QueueError(f"blocked_reason은 {', '.join(BLOCK_REASONS)} 중 하나여야 합니다.")
        target_draft = draft_id or row["draft_id"]
        if to_state == "published" and not target_draft:
            raise QueueError("게시 원장에 연결된 Draft가 없습니다. 먼저 게시 결과를 확인하세요.")
        if target_draft and (draft_id or to_state != "blocked"):
            _require_matching_draft(
                conn, target_draft, owner, row["product_key"], published=to_state == "published"
            )
        conn.execute(
            "UPDATE work_items SET state = ?, draft_id = ?, blocked_reason = ?, last_error = ?, updated_at = ?, "
            "lease_owner = CASE WHEN ? IN ('published', 'blocked') THEN NULL ELSE lease_owner END "
            "WHERE item_id = ?",
            (
                to_state,
                target_draft,
                blocked_reason,
                (error or "")[:500] or None,
                current,
                to_state,
                item_id,
            ),
        )
        updated = conn.execute("SELECT * FROM work_items WHERE item_id = ?", (item_id,)).fetchone()
    return _row(updated)


def list_items(state: str | None = None, limit: int = 50, *, owner=None) -> list[dict]:
    with connect() as conn:
        clauses, params = ["workflow = 'gallery'"], []
        if state:
            clauses.append("state = ?")
            params.append(state)
        if owner is not None:
            clauses.append("owner = ?")
            params.append(owner)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = conn.execute(
            "SELECT * FROM work_items" + where + " ORDER BY updated_at DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    return [_row(row) for row in rows]


def requeue_blocked(item_id: str, *, operator: str, reason: str, to_state="discovered") -> dict:
    """Explicit local operator recovery; never called by a lease or MCP retry.

    A fresh attempt budget starts only after preserving the complete old row.
    The operator must resolve the cause and review any attached draft first.
    """
    if not operator.strip() or not reason.strip():
        raise QueueError("운영자와 재개 사유가 필요합니다.")
    if to_state not in TRANSITIONS["blocked"]:
        raise QueueError("재개 상태는 discovered, unresolved, eligible 중 하나여야 합니다.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM work_items WHERE item_id=?", (item_id,)).fetchone()
        if not row or row["state"] != "blocked":
            raise QueueError("blocked 작업만 명시적으로 재개할 수 있습니다.")
        if (
            row["draft_id"]
            and conn.execute(
                "SELECT 1 FROM draft_publish_attempts WHERE draft_id=? AND status IN ('publishing','uncertain')",
                (row["draft_id"],),
            ).fetchone()
        ):
            raise QueueError("게시 결과가 불확실합니다. 먼저 Draft 게시 시도를 확인하세요.")
        now = time.time()
        conn.execute(
            "INSERT INTO work_item_recoveries(item_id,operator,reason,previous_json,to_state,created_at) VALUES (?,?,?,?,?,?)",
            (
                item_id,
                operator.strip(),
                reason.strip(),
                json.dumps(dict(row), ensure_ascii=False),
                to_state,
                now,
            ),
        )
        conn.execute(
            "UPDATE work_items SET state=?,attempts=0,lease_owner=NULL,lease_expires_at=NULL,run_id=NULL,"
            "blocked_reason=NULL,last_error=NULL,updated_at=? WHERE item_id=?",
            (to_state, now, item_id),
        )
        updated = conn.execute("SELECT * FROM work_items WHERE item_id=?", (item_id,)).fetchone()
    return _row(updated)


def recovery_history(item_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM work_item_recoveries WHERE item_id=? ORDER BY recovery_id", (item_id,)
        ).fetchall()
    return [{**dict(row), "previous": json.loads(row["previous_json"])} for row in rows]
