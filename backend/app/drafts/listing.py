"""Own-account summaries with bounded wiki queries and filter-bound keyset cursors."""

from __future__ import annotations

import base64
import binascii
import json
import math
import time
from datetime import UTC, datetime, timedelta

import app.core.hashing as hashing
import app.storage.legacy as legacy_records
from app.core.errors import AppError
from app.core.principal import DraftPrincipal
from app.drafts import service as drafts
from app.integrations.mediawiki import WikiApi, WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.publication import approvals as publication_store
from app.storage import catalog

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
        raise AppError("invalid_date_filter") from exc


def _live(rows, cookies):
    result = {}
    titles = list(dict.fromkeys(row["page_title"] for row in rows))
    api = WikiApi(cookies=cookies, timeout=15)
    for offset in range(0, len(titles), 50):
        group = titles[offset : offset + 50]
        try:
            data = api.get(action="query", prop="revisions", titles="|".join(group), rvprop="ids")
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
        raise AppError("invalid_list_filter")
    if len(title) > 300 or len(cursor) > 4096:
        raise AppError("invalid_list_filter")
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
    fingerprint = hashing.digest(filters)
    snapshot = time.time()
    boundary = None
    if cursor:
        try:
            decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
            if decoded["account_id"] != principal.account_id or decoded["filters"] != fingerprint:
                raise AppError("invalid_cursor")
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
                raise AppError("invalid_cursor")
        except (ValueError, KeyError, TypeError, binascii.Error) as exc:
            raise AppError("invalid_cursor") from exc
    field, direction = SORTS[sort]
    where = ["d.updated_at<=?"]
    values = [snapshot]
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
            if operator == "<=" and len(value) == 10:
                # The date picker includes the entire UTC end date. Explicit
                # timestamps keep their existing inclusive instant semantics.
                stamp = (datetime.fromtimestamp(stamp, UTC) + timedelta(days=1)).timestamp()
                operator = "<"
            where.append(f"{column}{operator}?")
            values.append(stamp)
    if completed is not None:
        where.append("coalesce(p.revision_id,0)>0" if completed else "coalesce(p.revision_id,0)<=0")
    if boundary:
        op = "<" if direction == "DESC" else ">"
        where.append(f"({field}{op}? OR ({field}=? AND d.draft_id{op}?))")
        values.extend((boundary[0], boundary[0], boundary[1]))
    rows, completions, approvals = catalog.read_page(
        where, values, field, direction, limit, principal
    )
    page = rows[:limit]
    live = _live(page, wiki_cookies) if page else {}
    items = []
    for row in page:
        draft = {**row, "validation": json.loads(row["validation_json"])}
        publication = bool(row["confirmed_revision_id"] and row["confirmed_revision_id"] > 0)
        current = live.get(row["page_title"])
        reasons = drafts.stale_reasons(draft, current) if current and not publication else []
        reason = reasons[0] if reasons else None
        stale = bool(reason) if current or publication else None
        current_record_hash = (
            legacy_records.product_record_hash(
                json.loads(row["current_record_json"]),
                row["record_wiki_title"],
                row["record_wiki_revision_id"],
                row["record_infobox_hash"],
            )
            if row["current_record_json"]
            else None
        )
        if (
            not publication
            and current_record_hash
            and row["record_hash"]
            and current_record_hash != row["record_hash"]
        ):
            stale, reason = True, "record_changed"
            reasons = [*reasons, reason]
        completion = completions.get(row["draft_id"])
        link = (
            {"product_id": row["product_id"], "record_hash": row["record_hash"]}
            if row["product_id"] is not None
            else None
        )
        approval_fingerprint = hashing.digest(
            publication_store.binding_for_link(draft, principal, link)
        )
        approval = publication_store.approval_view(
            draft, approvals.get((row["draft_id"], approval_fingerprint))
        )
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
                "review_completed": bool(completion == "draft_reported"),
                "stale": stale,
                "stale_reason": reason,
                "stale_reasons": reasons,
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
