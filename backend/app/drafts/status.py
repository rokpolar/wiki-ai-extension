"""Read frozen product links, publication receipts and private draft states."""

import json

import app.storage.legacy as legacy_records
from app.core.errors import AppError
from app.products import identity_aliases
from app.publication import approvals as publication_store
from app.publication import history as publication_history
from app.storage.db import read_connection

DOCUMENT_ACTIONS = ["prepare_document"]


def _empty(product_id="", **extra):
    return {
        "product_id": product_id or None,
        "state": "not_started",
        "outcome": None,
        "last_successful_step": None,
        "publications": [],
        "drafts": [],
        "next_actions": list(DOCUMENT_ACTIONS),
        "wiki_comparison_performed": False,
        **extra,
    }


def status(owner, product_id="", wiki_title="", wiki_cookies=None, *, principal=None):
    """Return stored state only; neither refresh the wiki nor update legacy checkpoints."""
    if not product_id and not wiki_title:
        raise ValueError("product_id or wiki_title is required")
    requested = product_id
    title_key = wiki_title.replace("_", " ").strip()
    with read_connection() as conn:
        if conn is None:
            return _empty(product_id)
        if principal and not publication_store.allowed_owner(conn, owner, principal):
            raise PermissionError("연결 계정과 저장된 계정 정체가 다릅니다.")
        if not product_id:
            raw = conn.execute(
                "SELECT product_id FROM product_records WHERE owner=? "
                "AND replace(wiki_title,'_',' ')=? COLLATE NOCASE "
                "UNION SELECT p.product_id FROM draft_products p JOIN drafts d "
                "ON d.draft_id=p.draft_id AND d.owner=p.owner WHERE p.owner=? "
                "AND replace(d.page_title,'_',' ')=? COLLATE NOCASE "
                "UNION SELECT product_id FROM document_publications WHERE owner=? "
                "AND replace(page_title,'_',' ')=? COLLATE NOCASE AND product_id IS NOT NULL",
                (owner, title_key, owner, title_key, owner, title_key),
            ).fetchall()
            ids = sorted({identity_aliases.resolve(conn, owner, row["product_id"]) for row in raw})
            if len(ids) > 1:
                return _empty(
                    state="ambiguous",
                    outcome="review",
                    candidates=ids,
                    next_actions=["select product_id", *DOCUMENT_ACTIONS],
                )
            product_id = ids[0] if ids else ""
        else:
            product_id = identity_aliases.resolve(conn, owner, product_id)
        ids = identity_aliases.lineage_ids(conn, owner, product_id) if product_id else []
        row = (
            conn.execute(
                "SELECT * FROM product_records WHERE owner=? AND product_id=?", (owner, product_id)
            ).fetchone()
            if product_id
            else None
        )
        record = dict(row) if row else None
        if record:
            if (
                title_key
                and record["wiki_title"]
                and record["wiki_title"].replace("_", " ").strip().casefold()
                != title_key.casefold()
            ):
                raise AppError("product_title_conflict")
            record["record_hash"] = legacy_records._stored_hash(record)
            record["record"] = json.loads(record.pop("record_json"))
            title_key = title_key or (record["wiki_title"] or "").replace("_", " ").strip()
        if ids:
            publications = publication_history.read_for_product(
                conn, owner, product_id, include_aliases=True
            )
            marks = ",".join("?" for _ in ids)
            drafts = conn.execute(
                "SELECT d.draft_id,d.page_title,d.mode,d.status,d.content_hash,d.base_revision_id,"
                "p.record_hash,d.updated_at FROM drafts d JOIN draft_products p "
                "ON p.draft_id=d.draft_id AND p.owner=d.owner WHERE d.owner=? "
                "AND p.product_id IN (" + marks + ") ORDER BY d.updated_at DESC,d.draft_id",
                (owner, *ids),
            ).fetchall()
        else:
            publications = [
                dict(r, published_revision_id=r["revision_id"], source="web_document")
                for r in conn.execute(
                    "SELECT * FROM document_publications WHERE owner=? AND "
                    "replace(page_title,'_',' ')=? COLLATE NOCASE AND revision_id>0 ORDER BY published_at DESC",
                    (owner, title_key),
                )
            ]
            drafts = conn.execute(
                "SELECT draft_id,page_title,mode,status,content_hash,base_revision_id,updated_at "
                "FROM drafts WHERE owner=? AND replace(page_title,'_',' ')=? COLLATE NOCASE "
                "ORDER BY updated_at DESC,draft_id",
                (owner, title_key),
            ).fetchall()
        if principal:
            publications = [
                p
                for p in publications
                if p.get("account_id") in {None, "", principal.account_id}
                and p.get("wiki_id") in {None, "", principal.wiki_id}
            ]
        parents = {
            r[0]
            for r in conn.execute(
                "SELECT v.parent_draft_id FROM draft_versions v JOIN drafts d ON d.draft_id=v.draft_id WHERE d.owner=?",
                (owner,),
            )
        }
        current = [
            dict(d)
            for d in drafts
            if d["status"] not in {"published", "cancelled", "expired"}
            and d["draft_id"] not in parents
        ]
        current_publication = any(
            not record
            or record["record_hash"] in {p.get("record_hash"), p.get("settled_record_hash")}
            or p.get("source") == "web_document"
            and p["published_at"] >= record["updated_at"]
            for p in publications
        )
        state = (
            "draft_saved"
            if current
            else "published"
            if current_publication
            else "record_saved"
            if record
            else "not_started"
        )
        result = _empty(
            product_id,
            state=state,
            outcome="published" if state == "published" else None,
            last_successful_step=state if state != "not_started" else None,
            drafts=[dict(d) for d in drafts],
            publications=publications,
            next_actions=["get_wiki_draft", *DOCUMENT_ACTIONS]
            if current
            else list(DOCUMENT_ACTIONS),
        )
        if record:
            result.update(
                record=record["record"],
                record_hash=record["record_hash"],
                wiki_title=record["wiki_title"],
            )
        if publications:
            result["publication"] = publications[0]
        if len(ids) > 1:
            result.update(
                canonical_product_id=product_id,
                historical_product_ids=ids[1:],
                requested_product_id=requested or product_id,
            )
        if len(current) == 1:
            result["draft_id"] = current[0]["draft_id"]
        elif len(current) > 1:
            result.update(state="ambiguous", candidate_draft_ids=[d["draft_id"] for d in current])
        return result
