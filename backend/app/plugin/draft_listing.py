"""Own-account summaries with bounded wiki queries and filter-bound keyset cursors."""

from __future__ import annotations

import base64
import binascii
import json
import math
import time
from datetime import UTC, datetime

from app.integrations.mediawiki import WikiApi, WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import drafts, publication_store, store
from app.plugin.principal import DraftPrincipal

SORTS = {
    "updated_desc": ("d.updated_at", "DESC"),
    "updated_asc": ("d.updated_at", "ASC"),
    "created_desc": ("d.created_at", "DESC"),
    "created_asc": ("d.created_at", "ASC"),
    "title_asc": ("lower(d.page_title)", "ASC"),
    "title_desc": ("lower(d.page_title)", "DESC"),
}


def _date(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (
            parsed.replace(tzinfo=UTC).timestamp() if parsed.tzinfo is None else parsed.timestamp()
        )
    except (ValueError, AttributeError) as exc:
        raise ValueError("invalid_date_filter") from exc


def _live(rows, cookies):
    result = {}
    titles = list(dict.fromkeys(row["page_title"] for row in rows))
    api = WikiApi(cookies=cookies, timeout=15)
    for offset in range(0, len(titles), 50):
        group = titles[offset : offset + 50]
        try:
            data = api.get(
                action="query", prop="revisions", titles="|".join(group), rvprop="ids", rvlimit=1
            )
        except WikiApiError:
            result.update(dict.fromkeys(group))
            continue
        pages = {page.get("title"): page for page in data.get("query", {}).get("pages", [])}
        aliases = {
            entry["from"]: entry["to"] for entry in data.get("query", {}).get("normalized", [])
        }
        for title in group:
            page = pages.get(aliases.get(title, title))
            if page is None:
                result[title] = None
            else:
                revision = (page.get("revisions") or [{}])[0].get("revid")
                result[title] = PageSnapshot(
                    title, "missing" not in page and "invalid" not in page, revision, None, "", ""
                )
    return result


def list_drafts(
    principal: DraftPrincipal,
    wiki_cookies: dict,
    *,
    status="",
    category="",
    title="",
    mode="",
    created_after="",
    created_before="",
    updated_after="",
    updated_before="",
    completed: bool | None = None,
    sort="updated_desc",
    limit=20,
    cursor="",
) -> dict:
    if sort not in SORTS or not 1 <= limit <= 100 or mode not in {"", "new", "edit"}:
        raise ValueError("invalid_list_filter")
    if len(title) > 300 or len(cursor) > 4096:
        raise ValueError("invalid_list_filter")
    filters = {
        "status": status,
        "category": category,
        "title": title,
        "mode": mode,
        "created_after": created_after,
        "created_before": created_before,
        "updated_after": updated_after,
        "updated_before": updated_before,
        "completed": completed,
        "sort": sort,
    }
    fingerprint = store.digest(filters)
    snapshot = time.time()
    boundary = None
    if cursor:
        try:
            decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
            if decoded["account_id"] != principal.account_id or decoded["filters"] != fingerprint:
                raise ValueError("invalid_cursor")
            snapshot = float(decoded["snapshot"])
            boundary = decoded["key"], decoded["draft_id"]
            valid_key = (
                isinstance(boundary[0], str)
                if sort.startswith("title_")
                else isinstance(boundary[0], (int, float))
                and not isinstance(boundary[0], bool)
                and math.isfinite(boundary[0])
            )
            if (
                not math.isfinite(snapshot)
                or snapshot > time.time()
                or not valid_key
                or not isinstance(boundary[1], str)
            ):
                raise ValueError("invalid_cursor")
        except (ValueError, KeyError, TypeError, binascii.Error) as exc:
            raise ValueError("invalid_cursor") from exc
    field, direction = SORTS[sort]
    where = [
        "((a.account_id=? AND a.wiki_id=? AND a.user_id=?) OR (a.owner IS NULL AND d.owner=?))",
        "d.updated_at<=?",
    ]
    values = [
        principal.account_id,
        principal.wiki_id,
        principal.user_id,
        principal.username,
        snapshot,
    ]
    for column, value in (
        ("d.status", status),
        ("json_extract(r.record_json,'$.category')", category),
        ("d.mode", mode),
    ):
        if value:
            where.append(f"{column}=?")
            values.append(value)
    if title:
        where.append("instr(lower(d.page_title),lower(?))>0")
        values.append(title.replace("_", " "))
    for column, operator, value in (
        ("d.created_at", ">=", created_after),
        ("d.created_at", "<=", created_before),
        ("d.updated_at", ">=", updated_after),
        ("d.updated_at", "<=", updated_before),
    ):
        stamp = _date(value)
        if stamp is not None:
            where.append(f"{column}{operator}?")
            values.append(stamp)
    if completed is not None:
        where.append("coalesce(p.revision_id,0)>0" if completed else "coalesce(p.revision_id,0)<=0")
    if boundary:
        op = "<" if direction == "DESC" else ">"
        where.append(f"({field}{op}? OR ({field}=? AND d.draft_id{op}?))")
        values.extend((boundary[0], boundary[0], boundary[1]))
    with store.connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                f"""
            SELECT d.*, {field} AS sort_key,l.product_id,l.record_hash,p.publication_id,p.revision_id AS confirmed_revision_id,
                   json_extract(r.record_json,'$.category') AS category
            FROM drafts d LEFT JOIN draft_owner_accounts a ON a.owner=d.owner
            LEFT JOIN draft_products l ON l.draft_id=d.draft_id
            LEFT JOIN product_records r ON r.owner=d.owner AND r.product_id=l.product_id
            LEFT JOIN publications p ON p.draft_id=d.draft_id
            WHERE {' AND '.join(where)} ORDER BY {field} {direction},d.draft_id {direction} LIMIT ?
        """,
                (*values, limit + 1),
            )
        ]
    page = rows[:limit]
    live = _live(page, wiki_cookies) if page else {}
    items = []
    for row in page:
        draft = {**row, "validation": json.loads(row["validation_json"])}
        publication = bool(row["confirmed_revision_id"] and row["confirmed_revision_id"] > 0)
        current = live.get(row["page_title"])
        reason = drafts._stale_reason(draft, current) if current and not publication else None
        stale = bool(reason) if current or publication else None
        record = (
            store.get_product_record(row["product_id"], row["owner"]) if row["product_id"] else None
        )
        if (
            not publication
            and record
            and row["record_hash"]
            and record["record_hash"] != row["record_hash"]
        ):
            stale, reason = True, "record_changed"
        completion = store.get_completion(row["draft_id"], row["owner"])
        approval = publication_store.approval_status(draft, principal)
        items.append(
            {
                key: row[key]
                for key in (
                    "draft_id",
                    "product_id",
                    "page_title",
                    "mode",
                    "status",
                    "category",
                    "record_hash",
                    "content_hash",
                    "base_revision_id",
                    "policy_version",
                    "schema_version",
                    "created_at",
                    "updated_at",
                    "publication_id",
                )
            }
            | {
                "published_revision_id": row["confirmed_revision_id"],
                "completed": publication,
                "review_completed": bool(
                    completion and completion.get("outcome") == "draft_reported"
                ),
                "stale": stale,
                "stale_reason": reason,
                "approval_status": approval["status"],
                "approval_channel": approval["channel"],
            }
        )
    next_cursor = None
    if len(rows) > limit:
        last = page[-1]
        next_cursor = (
            base64.urlsafe_b64encode(
                json.dumps(
                    {
                        "account_id": principal.account_id,
                        "filters": fingerprint,
                        "snapshot": snapshot,
                        "key": last["sort_key"],
                        "draft_id": last["draft_id"],
                    }
                ).encode()
            )
            .decode()
            .rstrip("=")
        )
    return {
        "drafts": items,
        "next_cursor": next_cursor,
        "limit": limit,
        "sort": sort,
        "snapshot_at": snapshot,
    }
