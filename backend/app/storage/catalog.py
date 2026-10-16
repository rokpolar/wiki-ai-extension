"""Bounded catalog reads for private drafts. Callers own filter validation."""

import json

from app.storage.pipeline import connect


def read_page(where, values, field, direction, limit, account_id):
    with connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                f"""
            SELECT d.*, {field} AS sort_key,l.product_id,l.record_hash,p.publication_id,p.revision_id AS confirmed_revision_id,
                   r.record_json AS current_record_json,r.wiki_title AS record_wiki_title,r.wiki_revision_id AS record_wiki_revision_id,r.infobox_hash AS record_infobox_hash,
                   json_extract(r.record_json,'$.category') AS category
            FROM drafts d LEFT JOIN draft_owner_accounts a ON a.owner=d.owner
            LEFT JOIN draft_products l ON l.draft_id=d.draft_id AND l.owner=d.owner
            LEFT JOIN product_records r ON r.owner=d.owner AND r.product_id=l.product_id
            LEFT JOIN publications p ON p.draft_id=d.draft_id
            WHERE {' AND '.join(where)} ORDER BY {field} {direction},d.draft_id {direction} LIMIT ?
        """,
                (*values, limit + 1),
            )
        ]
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
        approvals = {}
        for row in conn.execute(
            f"SELECT * FROM draft_approvals WHERE draft_id IN ({placeholders}) AND account_id=? ORDER BY created_at DESC,rowid DESC",
            (*ids, account_id),
        ):
            approvals.setdefault((row["draft_id"], row["binding_hash"]), dict(row))
    return rows, completions, approvals
