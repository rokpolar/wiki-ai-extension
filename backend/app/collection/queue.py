"""Work용 작업 큐 (SQLite 원장).

한 제품에 작업 하나만 둔다. lease를 가진 사용자만 상태를 바꿀 수 있다.
published로는 게시 원장(publications)에 실제 기록이 있을 때만 옮긴다. 큐가 직접 게시하지 않는다.
"""

from __future__ import annotations

import json
import time

from app.core.config import settings
from app.plugin import store

STATES = (
    "discovered",
    "unresolved",
    "eligible",
    "sourced",
    "drafted",
    "validated",
    "awaiting_approval",
    "published",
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


def enqueue(product_key: str, detail: dict | None = None, state: str = "discovered") -> dict:
    now = time.time()
    with store.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO work_items (item_id, product_key, state, detail_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                store.new_id("work"),
                product_key,
                state,
                json.dumps(detail or {}, ensure_ascii=False),
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM work_items WHERE product_key = ?", (product_key,)
        ).fetchone()
    return _row(row)


def _row(row) -> dict:
    data = dict(row)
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
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM work_items WHERE state NOT IN ('published', 'blocked') "
            "AND (lease_owner IS NULL OR lease_expires_at < ? OR lease_owner = ?) "
            "ORDER BY updated_at LIMIT ?",
            (current, owner, count),
        ).fetchall()
        for row in rows:
            cursor = conn.execute(
                "UPDATE work_items SET lease_owner = ?, lease_expires_at = ?, attempts = attempts + 1, "
                "updated_at = ? WHERE item_id = ? AND (lease_owner IS NULL OR lease_expires_at < ? OR lease_owner = ?)",
                (owner, current + settings.WORK_LEASE_SEC, current, row["item_id"], current, owner),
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
) -> dict:
    current = now or time.time()
    with store.connect() as conn:
        row = conn.execute("SELECT * FROM work_items WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            raise QueueError("작업이 없습니다.")
        if row["lease_owner"] != owner or (row["lease_expires_at"] or 0) < current:
            raise QueueError("이 작업의 lease가 없습니다. 다시 work_start_run으로 잡으세요.")
        if to_state not in TRANSITIONS[row["state"]]:
            raise QueueError(f"{row['state']}에서 {to_state}로 옮길 수 없습니다.")
        if to_state == "blocked" and blocked_reason not in BLOCK_REASONS:
            raise QueueError(f"blocked_reason은 {', '.join(BLOCK_REASONS)} 중 하나여야 합니다.")
        target_draft = draft_id or row["draft_id"]
        if to_state == "published":
            published = (
                conn.execute(
                    "SELECT 1 FROM publications WHERE draft_id = ?", (target_draft,)
                ).fetchone()
                if target_draft
                else None
            )
            if published is None:
                raise QueueError(
                    "게시 원장에 기록이 없습니다. publish_wiki_draft로 게시한 뒤 옮기세요."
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


def list_items(state: str | None = None, limit: int = 50) -> list[dict]:
    with store.connect() as conn:
        if state:
            rows = conn.execute(
                "SELECT * FROM work_items WHERE state = ? ORDER BY updated_at DESC LIMIT ?",
                (state, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM work_items ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
    return [_row(row) for row in rows]
