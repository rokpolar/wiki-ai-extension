"""Bounded catalog reads for private drafts. Callers own filter validation."""

import json
from typing import Any

from app.storage.pipeline import connect

_SORT_INDEXES = {
    "d.updated_at": "draft_owner_updated",
    "d.created_at": "draft_owner_created",
    "lower(d.page_title)": "draft_owner_title",
}


def read_page(where, values, field, direction, limit, principal):
    with connect() as conn:
        # Resolve both historical account names and the unbound legacy name
        # before reading drafts. Each owner uses an ordered range of its index.
        owners = conn.execute(
            "SELECT owner FROM draft_owner_accounts WHERE account_id=? AND wiki_id=? AND user_id=? "
            "UNION ALL SELECT ? WHERE NOT EXISTS (SELECT 1 FROM draft_owner_accounts WHERE owner=?)",
            (
                principal.account_id,
                principal.wiki_id,
                principal.user_id,
                principal.username,
                principal.username,
            ),
        ).fetchall()
        rows: list[dict[str, Any]] = []
        for owner in owners:
            rows.extend(
                dict(row)
                for row in conn.execute(
                    f"""
            SELECT d.draft_id,d.owner,d.page_title,d.mode,d.status,d.content_hash,
                   d.base_revision_id,d.policy_version,d.schema_version,d.validation_json,
                   d.created_at,d.updated_at,
                   {field} AS sort_key,l.product_id,l.record_hash,p.publication_id,p.revision_id AS confirmed_revision_id,
                   r.record_json AS current_record_json,r.wiki_title AS record_wiki_title,r.wiki_revision_id AS record_wiki_revision_id,r.infobox_hash AS record_infobox_hash,
                   json_extract(r.record_json,'$.category') AS category
            FROM drafts d INDEXED BY {_SORT_INDEXES[field]}
            LEFT JOIN draft_products l ON l.draft_id=d.draft_id AND l.owner=d.owner
            LEFT JOIN product_records r ON r.owner=d.owner AND r.product_id=l.product_id
            LEFT JOIN publications p ON p.draft_id=d.draft_id
            WHERE d.owner=? AND {' AND '.join(where)} ORDER BY {field} {direction},d.draft_id {direction} LIMIT ?
        """,
                    (owner["owner"], *values, limit + 1),
                )
            )
        rows.sort(key=lambda row: (row["sort_key"], row["draft_id"]), reverse=direction == "DESC")
        rows = rows[: limit + 1]
        ids = [row["draft_id"] for row in rows[:limit]]
        if not ids:
            return rows, {}, {}
        placeholders = ",".join("?" for _ in ids)
        completions = {
            row["draft_id"]: json.loads(row["result_json"]).get("outcome")
            for row in conn.execute(
                f"SELECT c.draft_id,c.result_json FROM draft_completions c JOIN drafts d ON d.draft_id=c.draft_id AND d.owner=c.owner WHERE c.draft_id IN ({placeholders})",
                ids,
            )
        }
        approvals: dict[tuple[str, str], dict[str, Any]] = {}
        for row in conn.execute(
            f"SELECT * FROM draft_approvals WHERE draft_id IN ({placeholders}) AND account_id=? ORDER BY created_at DESC,rowid DESC",
            (*ids, principal.account_id),
        ):
            approvals.setdefault((row["draft_id"], row["binding_hash"]), dict(row))
    return rows, completions, approvals
