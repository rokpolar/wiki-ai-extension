"""Work용 작업 큐 (SQLite 원장).

한 제품에 작업 하나만 둔다. lease를 가진 사용자만 상태를 바꿀 수 있다.
published로는 게시 원장(publications)에 실제 기록이 있을 때만 옮긴다. 큐가 직접 게시하지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid

from app.products.normalize import normalize_sku
from app.storage.pipeline import connect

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
