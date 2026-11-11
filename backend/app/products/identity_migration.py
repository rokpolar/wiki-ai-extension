"""Guarded canonical-ID migration on an SQLite BACKUP COPY, never the live DB.

The input includes reviewed merged Records and the corresponding current wiki
projections. Historical Records, drafts and publication receipts are immutable.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import app.storage.db as db
import app.storage.legacy as legacy_records
from app.core.config import settings
from app.products import identity_aliases
from app.products.normalize import identity_key
from app.products.record import normalize_record
from app.storage.db import open_sqlite, transaction


def _fact(value):
    """Compare a factual claim without source-id naming differences."""
    if isinstance(value, dict):
        return {
            k: _fact(v)
            for k, v in value.items()
            if k not in {"source_ids", "source_id", "checked_at"}
        }
    if isinstance(value, list):
        return [_fact(item) for item in value]
    return value


def _identity(item):
    if not isinstance(item, dict):
        raise ValueError("invalid_reconciliation_item")
    return item


def _covered_by_optional_source_conflict(proposed, field, previous):
    """Allow a disputed optional value to move into explicit conflict evidence."""
    sources = {source.get("source_id") for source in proposed.get("sources") or []}
    for conflict in proposed.get("source_conflicts") or []:
        if conflict.get("severity") != "optional" or conflict.get("field", "").removeprefix(
            "$."
        ) not in (field, field.removeprefix("fields.")):
            continue
        alternatives = conflict.get("alternatives") or []
        distinct = {
            json.dumps(_fact(item.get("value")), sort_keys=True, ensure_ascii=False)
            for item in alternatives
            if isinstance(item, dict) and "value" in item
        }
        if len(distinct) < 2:
            continue
        if not any(_fact(item) == _fact(previous) for item in alternatives):
            continue
        if not all(
            isinstance(item, dict) and item.get("source_ids") and set(item["source_ids"]) <= sources
            for item in alternatives
        ):
            continue
        if not set(conflict.get("source_ids") or []) <= sources:
            continue
        return True
    return False


def _preserve_facts(
    original, proposed, overrides, origin, config_aliases=None, unmapped_extractions=None
):
    """Preserve every reviewed fact, including SKU details and conditional data."""
    for field, value in (original.get("fields") or {}).items():
        new_value = (proposed.get("fields") or {}).get(field)
        if new_value is None:
            if _covered_by_optional_source_conflict(proposed, f"fields.{field}", value):
                continue
            raise ValueError(f"data_loss:{origin}:fields.{field}")
        if _fact(value) != _fact(new_value):
            reason = overrides.get(field)
            if not isinstance(reason, str) or len(reason.strip()) < 16:
                raise ValueError(f"unreviewed_fact_change:{origin}:fields.{field}")
    for section in ("configurations", "skus"):
        before = original.get(section) or []
        after = proposed.get(section) or []
        if len(after) < len(before) and section != "configurations":
            raise ValueError(f"data_loss:{origin}:{section}")
        for index, item in enumerate(before):
            if not isinstance(item, dict):
                raise ValueError(f"invalid_original:{origin}:{section}[{index}]")
            key = next((k for k in ("sku", "model_number", "name") if item.get(k)), None)
            if key is None:
                raise ValueError(f"missing_identity:{origin}:{section}[{index}]")
            old_identity = str(item[key])
            target = old_identity
            if section == "configurations":
                alias = (config_aliases or {}).get(old_identity)
                if alias is not None:
                    if (
                        not isinstance(alias, dict)
                        or not isinstance(alias.get("to"), str)
                        or not isinstance(alias.get("reason"), str)
                        or len(alias["reason"].strip()) < 20
                    ):
                        raise ValueError(f"unreviewed_configuration_alias:{old_identity}")
                    target = alias["to"]
            matches = [
                candidate
                for candidate in after
                if identity_key(str(candidate.get(key) or "")) == identity_key(target)
            ]
            if len(matches) != 1:
                raise ValueError(f"data_loss:{origin}:{section}.{old_identity}")
            new_item = matches[0]
            for name, value in item.items():
                if name == key or name == "source_ids":
                    continue
                if name not in new_item:
                    raise ValueError(f"data_loss:{origin}:{section}.{old_identity}.{name}")
                if _fact(value) != _fact(new_item[name]):
                    reason = overrides.get(f"{section}.{old_identity}.{name}")
                    if not isinstance(reason, str) or len(reason.strip()) < 16:
                        raise ValueError(
                            f"unreviewed_fact_change:{origin}:{section}.{old_identity}.{name}"
                        )
    for section in ("revisions", "source_conflicts"):
        for index, old_item in enumerate(original.get(section) or []):
            if not any(_fact(old_item) == _fact(item) for item in proposed.get(section) or []):
                raise ValueError(f"data_loss:{origin}:{section}[{index}]")
    original_unmapped = original.get("unmapped_facts") or []
    proposed_unmapped = proposed.get("unmapped_facts") or []
    extractions = unmapped_extractions or {}
    for index, old_fact in enumerate(original_unmapped):
        if any(_fact(old_fact) == _fact(item) for item in proposed_unmapped):
            continue
        name = old_fact.get("name") if isinstance(old_fact, dict) else None
        approved = extractions.get(name) if name else None
        if (
            not approved
            or not isinstance(approved, dict)
            or not isinstance(approved.get("reason"), str)
            or len(approved["reason"].strip()) < 30
            or approved.get("evidence_destination") != "immutable_original_record_snapshot"
        ):
            raise ValueError(f"data_loss:{origin}:unmapped_facts[{index}]")
        if any(item.get("name") == name for item in proposed_unmapped):
            raise ValueError(f"unmapped_fact_changed_instead_of_extracted:{name}")
    old_aliases = {identity_key(alias) for alias in original.get("aliases") or [] if alias}
    new_aliases = {identity_key(alias) for alias in proposed.get("aliases") or [] if alias}
    if not old_aliases <= new_aliases:
        raise ValueError(f"data_loss:{origin}:aliases")
    for key in ("hardware_revision", "variant"):
        value = original.get(key)
        if value and _fact(value) != _fact(proposed.get(key)):
            raise ValueError(f"version_scope_changed:{origin}:{key}")
    after_sources = proposed.get("sources") or []
    for index, old_source in enumerate(original.get("sources") or []):
        old_id = old_source.get("source_id")
        matching = [
            src
            for src in after_sources
            if (
                src.get("source_id") == old_id
                if old_id
                else src.get("url") == old_source.get("url")
            )
        ]
        if not matching:
            raise ValueError(f"source_provenance_lost:{origin}:{index}")
        if not any(
            src.get("url") == old_source.get("url")
            and _fact(src.get("applies_to")) == _fact(old_source.get("applies_to"))
            for src in matching
        ):
            raise ValueError(f"source_scope_changed:{origin}:{index}")


def _conflict_ids(conn, owner, title):
    records = conn.execute(
        "SELECT product_id FROM product_records WHERE owner=? AND "
        "replace(wiki_title,'_',' ')=? COLLATE NOCASE",
        (owner, title.replace("_", " ")),
    ).fetchall()
    receipts = conn.execute(
        "SELECT DISTINCT product_id FROM document_publications "
        "WHERE owner=? AND replace(page_title,'_',' ')=? COLLATE NOCASE "
        "AND product_id IS NOT NULL",
        (owner, title.replace("_", " ")),
    ).fetchall()
    drafts = conn.execute(
        "SELECT DISTINCT p.product_id FROM draft_products p "
        "JOIN drafts d ON d.draft_id=p.draft_id WHERE p.owner=? "
        "AND replace(d.page_title,'_',' ')=? COLLATE NOCASE",
        (owner, title.replace("_", " ")),
    ).fetchall()
    legacy_receipts = conn.execute(
        "SELECT DISTINCT i.product_id FROM publication_products i "
        "JOIN publications p ON p.draft_id=i.draft_id AND p.owner=i.owner "
        "WHERE i.owner=? AND replace(p.page_title,'_',' ')=? COLLATE NOCASE",
        (owner, title.replace("_", " ")),
    ).fetchall()
    return {r["product_id"] for r in [*records, *receipts, *drafts, *legacy_receipts]}


def _migration(conn, owner, wiki_id, account_id, mapping, reviewed):
    canonical = mapping["canonical_product_id"]
    old_id = mapping["existing_record_id"]
    receipt_id = mapping["previous_publication_id"]
    title = mapping["current_page_title"]
    rev = mapping["expected_wiki_revision_id"]
    submitted = mapping["previous_submission_id"]
    new_record = _identity(reviewed["merged_record"])
    live_record = _identity(reviewed["live_projection_record"])
    overrides = reviewed.get("approved_field_overrides") or {}
    if (
        reviewed.get("review_status") != "approved"
        or reviewed.get("approval_scope") != "backup_copy_only"
    ):
        raise ValueError("merged_record_review_required")
    if reviewed.get("verified_live_revision_id") != rev:
        raise ValueError("wiki_revision_drift")
    if new_record.get("product_id") != canonical:
        raise ValueError("proposed_canonical_id_mismatch")
    if (
        new_record.get("category") != mapping["category"]
        or identity_key(new_record.get("manufacturer", "")) != identity_key(mapping["manufacturer"])
        or identity_key(new_record.get("model", "")) != identity_key(mapping["official_model"])
    ):
        raise ValueError("official_model_identity_mismatch")
    validation = normalize_record(new_record)
    if not validation["ok"]:
        raise ValueError("invalid_merged_record")
    new_record = validation["normalized_record"]
    current = conn.execute(
        "SELECT * FROM product_records WHERE owner=? AND product_id=?",
        (owner, old_id),
    ).fetchone()
    if not current or legacy_records._stored_hash(current) != mapping["existing_record_hash"]:
        raise ValueError("original_record_hash_changed")
    if current["wiki_title"] != title:
        raise ValueError("original_record_page_changed")
    original = json.loads(current["record_json"])
    aliases = reviewed.get("approved_configuration_aliases") or {}
    extracts = reviewed.get("approved_unmapped_fact_extractions") or {}
    _preserve_facts(original, new_record, overrides, "stored", aliases, extracts)
    _preserve_facts(live_record, new_record, overrides, "wiki", aliases, extracts)
    receipt = conn.execute(
        "SELECT * FROM document_publications WHERE owner=? AND account_id=? "
        "AND wiki_id=? AND submission_id=? AND product_id=? "
        "AND page_title=? AND revision_id=?",
        (owner, account_id, wiki_id, submitted, receipt_id, title, rev),
    ).fetchone()
    if not receipt:
        raise ValueError("publication_receipt_changed")
    scoped_ids = (old_id, receipt_id, canonical)
    other_records = conn.execute(
        "SELECT wiki_title FROM product_records WHERE owner=? " "AND product_id IN (?,?,?)",
        (owner, *scoped_ids),
    ).fetchall()
    if any(row["wiki_title"] and row["wiki_title"] != title for row in other_records):
        raise ValueError("identity_shared_across_titles")
    other_receipts = conn.execute(
        "SELECT page_title,account_id,wiki_id,revision_id,published_at FROM document_publications "
        "WHERE owner=? AND product_id IN (?,?,?) UNION ALL "
        "SELECT p.page_title,i.account_id,i.wiki_id,p.revision_id,p.published_at "
        "FROM publications p JOIN publication_products i "
        "ON i.draft_id=p.draft_id AND i.owner=p.owner "
        "WHERE i.owner=? AND i.product_id IN (?,?,?)",
        (owner, *scoped_ids, owner, *scoped_ids),
    ).fetchall()
    if any(
        (row["page_title"], row["account_id"], row["wiki_id"]) != (title, account_id, wiki_id)
        for row in other_receipts
    ):
        raise ValueError("identity_shared_across_wikis_or_titles")
    allowed = {old_id, receipt_id, canonical}
    if not _conflict_ids(conn, owner, title) <= allowed:
        raise ValueError("unreviewed_third_product_id")
    if any(
        row["revision_id"] > rev or row["published_at"] > receipt["published_at"]
        for row in other_receipts
    ):
        raise ValueError("publication_revision_drift")
    if conn.execute(
        "SELECT 1 FROM draft_publish_attempts a JOIN drafts d ON d.draft_id=a.draft_id "
        "LEFT JOIN draft_products p ON p.draft_id=d.draft_id AND p.owner=d.owner "
        "WHERE d.owner=? AND (p.product_id IN (?,?,?) "
        "OR replace(d.page_title,'_',' ')=? COLLATE NOCASE) "
        "AND a.status IN ('publishing','uncertain')",
        (owner, old_id, receipt_id, canonical, title.replace("_", " ")),
    ).fetchone():
        raise ValueError("publication_attempt_unsettled")
    if conn.execute(
        "SELECT 1 FROM drafts d LEFT JOIN draft_products p "
        "ON p.draft_id=d.draft_id AND p.owner=d.owner "
        "WHERE d.owner=? AND (p.product_id IN (?,?,?) "
        "OR replace(d.page_title,'_',' ')=? COLLATE NOCASE) "
        "AND d.status NOT IN ('published','cancelled','expired')",
        (owner, old_id, receipt_id, canonical, title.replace("_", " ")),
    ).fetchone():
        raise ValueError("active_draft_requires_review")
    if conn.execute(
        "SELECT 1 FROM publication_targets WHERE wiki_id=? " "AND title_key=?",
        (wiki_id, title.replace("_", " ").strip()),
    ).fetchone():
        raise ValueError("publication_target_locked")
    if conn.execute(
        "SELECT 1 FROM document_submissions s "
        "JOIN document_preparations p ON p.preparation_id=s.preparation_id "
        "WHERE p.wiki_id=? AND p.title_key=? "
        "AND s.state IN ('pending','publishing','uncertain')",
        (wiki_id, title.replace("_", " ").strip()),
    ).fetchone():
        raise ValueError("document_submission_unsettled")
    if conn.execute(
        "SELECT 1 FROM product_write_locks WHERE product_id IN (?,?,?) AND expires_at>?",
        (*scoped_ids, time.time()),
    ).fetchone():
        raise ValueError("product_submission_unsettled")
    pending_products = conn.execute(
        "SELECT p.payload_json FROM product_submissions s JOIN product_preparations p "
        "ON p.preparation_id=s.preparation_id WHERE p.owner=? "
        "AND s.result_json IS NULL AND s.claim_token IS NOT NULL",
        (owner,),
    ).fetchall()
    for pending in pending_products:
        payload = json.loads(pending["payload_json"])
        if (payload.get("product") or {}).get("product_id") in scoped_ids or payload.get(
            "page_title"
        ) == title:
            raise ValueError("product_submission_unsettled")
    if identity_aliases.resolve(conn, owner, canonical) != canonical:
        raise ValueError("canonical_id_already_alias")
    target = conn.execute(
        "SELECT * FROM product_records WHERE owner=? AND product_id=?",
        (owner, canonical),
    ).fetchone()
    candidate_hash = legacy_records.product_record_hash(new_record, title, None, None)
    previous = conn.execute(
        "SELECT * FROM product_identity_migrations " "WHERE owner=? AND canonical_id=?",
        (owner, canonical),
    ).fetchone()
    if previous:
        expected_aliases = {value: title for value in (old_id, receipt_id) if value != canonical}
        actual_aliases = {
            row["legacy_id"]: row["wiki_title"]
            for row in conn.execute(
                "SELECT legacy_id,wiki_title FROM product_identity_aliases "
                "WHERE owner=? AND canonical_id=?",
                (owner, canonical),
            )
        }
        if (
            previous["source_record_hash"] != mapping["existing_record_hash"]
            or previous["migrated_record_hash"] != candidate_hash
            or previous["submission_id"] != submitted
            or previous["wiki_title"] != title
            or previous["source_record_id"] != old_id
            or previous["publication_id"] != receipt_id
            or previous["publication_revision"] != rev
            or previous["original_record_json"] != current["record_json"]
            or previous["migrated_record_json"] != json.dumps(new_record, ensure_ascii=False)
            or actual_aliases != expected_aliases
            or not target
            or legacy_records._stored_hash(target) != candidate_hash
        ):
            raise ValueError("identity_migration_replay_conflict")
        return {"canonical_product_id": canonical, "already": True}
    if target:
        raise ValueError("canonical_record_already_exists")
    if conn.execute(
        "SELECT 1 FROM product_identity_aliases " "WHERE owner=? AND canonical_id=?",
        (owner, canonical),
    ).fetchone():
        raise ValueError("partial_alias_migration")
    # No source record is deleted. No receipt or draft ID is rewritten.
    conn.execute(
        "INSERT INTO product_records VALUES (?,?,?,?,?,?,?)",
        (
            canonical,
            owner,
            json.dumps(new_record, ensure_ascii=False),
            title,
            None,
            None,
            time.time(),
        ),
    )
    saved = conn.execute(
        "SELECT * FROM product_records WHERE owner=? AND product_id=?",
        (owner, canonical),
    ).fetchone()
    legacy_records._remember_record(conn, current)
    legacy_records._remember_record(conn, saved)
    identity_aliases.register(conn, owner, old_id, canonical, title)
    identity_aliases.register(conn, owner, receipt_id, canonical, title)
    conn.execute(
        "INSERT INTO product_identity_migrations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            owner,
            canonical,
            title,
            old_id,
            mapping["existing_record_hash"],
            receipt_id,
            submitted,
            rev,
            candidate_hash,
            current["record_json"],
            json.dumps(new_record, ensure_ascii=False),
            time.time(),
        ),
    )
    return {"canonical_product_id": canonical, "already": False}


def _backup_copy(source, output):
    """Copy committed WAL pages in short steps; stop on contention or a deadline."""
    deadline = time.monotonic() + 10

    def progress(status, _remaining, _total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise ValueError("source_database_busy")
        if time.monotonic() > deadline:
            raise ValueError("source_backup_timeout")

    with (
        closing(open_sqlite(source, mode="ro", timeout=0.1, row_factory=None)) as original,
        closing(open_sqlite(output, timeout=5, row_factory=None)) as copied,
    ):
        original.execute("PRAGMA query_only=ON")
        original.backup(copied, pages=64, progress=progress, sleep=0.01)


def migrate_backup_copy(
    source, output, plan, proposals, *, owner, wiki_id, account_id, selected_queue_indices=None
):
    """Atomically stage selected mappings in a new DB copy, never the source."""
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or not source.is_file():
        raise ValueError("source_and_new_output_required")
    if not owner or not wiki_id or not account_id:
        raise ValueError("owner_account_wiki_scope_required")
    all_mappings = plan["mappings"]
    if len(all_mappings) != 7 or len({m["canonical_product_id"] for m in all_mappings}) != 7:
        raise ValueError("unexpected_identity_plan")
    known = {m["queue_index"] for m in all_mappings}
    if len(known) != 7:
        raise ValueError("duplicate_queue_index")
    proposed = {p["queue_index"]: p for p in proposals["items"]}
    if len(proposed) != len(proposals["items"]) or set(proposed) != known:
        raise ValueError("missing_or_extra_reviewed_record")
    selected = known if selected_queue_indices is None else set(selected_queue_indices)
    if (
        not selected
        or not selected <= known
        or (selected_queue_indices is not None and len(selected) != len(selected_queue_indices))
    ):
        raise ValueError("invalid_migration_selection")
    mappings = [m for m in all_mappings if m["queue_index"] in selected]
    output.parent.mkdir(parents=True, exist_ok=True)
    sidecars = [
        Path(str(output) + suffix) for suffix in ("-wal", "-shm", "-journal", ".initialize.lock")
    ]
    if any(path.exists() or path.is_symlink() for path in sidecars):
        raise FileExistsError("output_sidecar_already_exists")
    descriptor = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    try:
        _backup_copy(source, output)
        old_path = settings.PLUGIN_DB_PATH
        try:
            settings.PLUGIN_DB_PATH = str(output)
            with db.connect() as conn:
                with transaction(conn):
                    results = [
                        _migration(
                            conn,
                            owner,
                            wiki_id,
                            account_id,
                            mapping,
                            proposed[mapping["queue_index"]],
                        )
                        for mapping in mappings
                    ]
            with db.connect() as conn:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                receipts = conn.execute(
                    "SELECT COUNT(*) FROM document_publications WHERE owner=? AND wiki_id=?",
                    (owner, wiki_id),
                ).fetchone()[0]
                alias_count = conn.execute(
                    "SELECT COUNT(*) FROM product_identity_aliases WHERE owner=?",
                    (owner,),
                ).fetchone()[0]
            if integrity != "ok":
                raise ValueError("backup_copy_integrity_failure")
        finally:
            settings.PLUGIN_DB_PATH = old_path
        return {
            "source_unchanged": True,
            "backup_copy": str(output),
            "results": results,
            "selected_queue_indices": sorted(selected),
            "skipped_queue_indices": sorted(known - selected),
            "aliases_count": alias_count,
            "receipts_count": receipts,
            "integrity": integrity,
            "deployment": "operator_review_required",
        }
    except BaseException:
        for path in [output, *sidecars]:
            path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--reviewed-records", type=Path, required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--wiki-id", required=True)
    parser.add_argument("--account-id", required=True)
    parser.add_argument(
        "--queue-indices",
        type=int,
        nargs="+",
        default=None,
        help="Explicit subset for copy-only migration; omission selects all seven.",
    )
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    proposals = json.loads(args.reviewed_records.read_text(encoding="utf-8"))
    outcome = migrate_backup_copy(
        args.source,
        args.output,
        plan,
        proposals,
        owner=args.owner,
        wiki_id=args.wiki_id,
        account_id=args.account_id,
        selected_queue_indices=args.queue_indices,
    )
    print(json.dumps(outcome, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
