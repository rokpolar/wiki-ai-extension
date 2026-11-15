"""Map existing identity evidence without issuing IDs or contacting a service."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.hashing import digest as core_digest

INPUTS = {
    "inventory": "inventory/latest-inventory.json",
    "id_queue": "remediation/product-id-queue.json",
    "backfill_queue": "remediation/queue.json",
    "plan": "remediation/canonical-product-id-plan.json",
    "migration": "remediation/production-migration-2026-11-07.json",
    "publications": "remediation/backfill-publication-2026-11-08.json",
    "reconciliation": "remediation/post-deletion-evidence-2026-11-09.json",
}


# Audit event hashes use the shared compact JSON digest (pinned by the hash golden test).
digest = core_digest


def build_inventory(repo: Path, *, source_commit: str, generated_at: str) -> dict:
    root = repo / "docs/audits/infobox-backfill"
    inputs, hashes = {}, {}
    for key, relative in INPUTS.items():
        path = root / relative
        raw = path.read_bytes()
        inputs[key] = json.loads(raw)
        hashes[str(path.relative_to(repo))] = hashlib.sha256(raw).hexdigest()
    snapshot = inputs["inventory"]
    all_rows = snapshot["rows"]
    if (
        snapshot["total_pages"] != len(all_rows)
        or Counter(r["status"] for r in all_rows) != snapshot["counts"]
    ):
        raise ValueError("Source inventory totals/status counts disagree")
    if len({r["page_id"] for r in all_rows}) != len(all_rows):
        raise ValueError("Duplicate inventory page IDs")
    rows = [r for r in all_rows if r["review_classification"] == "product_document"]
    tests = [r["page_id"] for r in all_rows if r["review_classification"] == "test_document"]
    deleted = [r["page_id"] for r in inputs["reconciliation"]["deletions"]]
    if len(rows) + len(tests) != len(all_rows) or len(set(deleted)) != len(deleted):
        raise ValueError("Unknown source classification or duplicate deleted IDs")
    if len(rows) != 312 or len(tests) != 16 or len(deleted) != 10:
        raise ValueError("Population differs from the reviewed 312/16/10 baseline")
    if set(deleted) & {r["page_id"] for r in rows} or not all(r["projection_valid"] for r in rows):
        raise ValueError("Deleted/invalid product in the preparation population")
    queue = inputs["id_queue"]["items"]
    checks = inputs["reconciliation"]["product_id_queue_checks"]
    if len(queue) != 302 or len(checks) != 302:
        raise ValueError("Incomplete historical Product ID evidence")
    by_index = {c["queue_index"]: c for c in checks}
    if len(by_index) != 302:
        raise ValueError("Duplicate historical queue indices")
    ledger = {}
    for index, item in enumerate(queue):
        check = by_index[item["queue_index"]]
        if not check["wiki_exists"] or check["original_title"] != item["wiki_title"]:
            raise ValueError("Historical page ID/title linkage is not established")
        if check["page_id"] in ledger:
            raise ValueError("Multiple historical ledger items for one page")
        ledger[check["page_id"]] = (index, item, check)
    plan = inputs["plan"]
    migration = inputs["migration"]
    mappings = {m["queue_index"]: (idx, m) for idx, m in enumerate(plan["mappings"])}
    observed = {m["canonical_product_id"] for m in migration["products"]}
    expected = {m["canonical_product_id"] for _, m in mappings.values()}
    if (
        len(mappings) != 7
        or len(expected) != 7
        or observed != expected
        or migration["status"] != "PASS"
        or plan["production_execution"]["status"] != "PASS"
        or migration["alias_delta"] != 9
        or migration["migration_delta"] != 7
        or any(
            m["data_migration_status"] != "applied_to_production_with_legacy_history_preserved"
            for _, m in mappings.values()
        )
    ):
        raise ValueError("Canonical plan and recorded production execution disagree")
    backfill = {i["wiki_title"]: i for i in inputs["backfill_queue"]["items"]}
    if (
        len(backfill) != 14
        or Counter(i["current_status"] for i in backfill.values())
        != {"PUBLISHED": 3, "WIKI_UPDATED": 1, "DELETED": 10}
        or not all(i["terminal"] and not i["automation_eligible"] for i in backfill.values())
    ):
        raise ValueError("Earlier Backfill queue is not the reviewed terminal 14-item corpus")
    published = {}
    for idx, item in enumerate(inputs["publications"]["published"]):
        guard = backfill[item["page_title"]]
        if not item["published"] or not item["receipt_verified"]:
            raise ValueError("Publication evidence is not confirmed")
        published[guard["page_id"]] = (idx, item)

    def ref(key, pointer=""):
        return f"docs/audits/infobox-backfill/{INPUTS[key]}#{pointer}"

    products = []
    alias_count = 0
    for row in sorted(rows, key=lambda r: r["page_id"]):
        pid = row["page_id"]
        identity = row["structured_identity"]
        embedded = identity.get("product_id")
        known, canonical, receipt_revision = None, None, None
        aliases, record_ids, flags = [], [], []
        refs = [ref("inventory", f"/rows/{all_rows.index(row)}")]
        status = "EMBEDDED_ID_ONLY" if embedded else "NOT_VERIFIED"
        migration_state = "NOT_APPLICABLE"
        if pid in ledger:
            idx, item, check = ledger[pid]
            if (check["current_title"], check["current_revision_id"]) != (
                row["page_title"],
                row["wiki_revision_id"],
            ):
                raise ValueError("Current snapshot and historical reconciliation differ")
            refs.append(ref("id_queue", f"/items/{idx}"))
            known = item.get("existing_product_id")
            receipt_revision = item.get("latest_publication_revision_id")
            status = "HISTORICAL_LEDGER_ONLY" if known else "NOT_VERIFIED"
            if item["queue_index"] in mappings:
                map_idx, mapping = mappings[item["queue_index"]]
                known = mapping["previous_publication_id"]
                receipt_revision = mapping["previous_publication_revision_id"]
                canonical = mapping["canonical_product_id"]
                aliases = sorted(set(mapping["historical_ids"]) - {canonical})
                record_ids = [mapping["existing_record_id"]]
                alias_count += len(aliases)
                status = "HISTORICAL_CANONICAL_ALIAS_RESOLVED"
                migration_state = "APPLIED_HISTORICAL_EVIDENCE_ONLY"
                refs.extend([ref("plan", f"/mappings/{map_idx}"), ref("migration")])
            elif item.get("revision_reconciliation"):
                flags.append("HISTORICAL_RECEIPT_REVISION_DRIFT_IMAGE_ONLY_EXPLAINED")
        if pid in published:
            idx, publication = published[pid]
            if publication["revision_id"] != row["wiki_revision_id"]:
                raise ValueError("Publication revision differs; explicit review is required")
            if known and known != publication["product_id"]:
                raise ValueError("Conflicting historical publications")
            known = publication["product_id"]
            receipt_revision = publication["revision_id"]
            refs.append(ref("publications", f"/published/{idx}"))
            status = "HISTORICAL_PUBLICATION_AND_EMBEDDED_ID"
        allowed_lineage = {x for x in [known, canonical, *aliases] if x}
        if embedded and known and embedded not in allowed_lineage:
            status = "AMBIGUOUS"
            flags.append("EMBEDDED_LEDGER_ID_DISAGREEMENT")
        if pid == 136:
            flags.extend(
                [
                    "TITLE_MOVED_PAGE_ID_PRESERVED",
                    "RECORD_SAVE_NOT_ESTABLISHED",
                    "NVIDIA_MEMORY_BUS_SOURCE_REVIEW_HISTORY_ISSUE_58",
                ]
            )
            refs.extend(
                [
                    ref("reconciliation", "/preserved_documents/0"),
                    "https://github.com/rokpolar/wiki-ai-extension/issues/58",
                ]
            )
        products.append(
            {
                "page_id": pid,
                "wiki_title": row["page_title"],
                "wiki_revision_id": row["wiki_revision_id"],
                "category": row["categories"][0],
                **{
                    key: identity.get(key)
                    for key in (
                        "manufacturer",
                        "model",
                        "variant",
                        "hardware_revision",
                        "model_number",
                    )
                },
                "embedded_product_id": embedded,
                "known_product_id": known,
                "canonical_product_id": canonical,
                "historical_alias_ids": aliases,
                "historical_record_ids": record_ids,
                "historical_receipt_revision_id": receipt_revision,
                "identity_status": status,
                "identity_evidence_level": "HISTORICAL_EVIDENCE_ONLY",
                "live_identity_lookup_status": "NOT_VERIFIED",
                "canonical_migration_status": migration_state,
                "projection_valid": row["projection_valid"],
                "historical_flags": flags,
                "source_count_observed_in_snapshot": row["source_count"],
                "evidence_refs": refs,
            }
        )
    if set(ledger) - {p["page_id"] for p in products}:
        raise ValueError("Historical ledger page absent from the product population")
    links: dict[Any, Any] = {}
    for product in products:
        ids = {
            product["embedded_product_id"],
            product["known_product_id"],
            product["canonical_product_id"],
            *product["historical_alias_ids"],
            *product["historical_record_ids"],
        } - {None}
        for product_id in ids:
            links.setdefault(product_id, set()).add(product["page_id"])
    shared = {key: sorted(value) for key, value in links.items() if len(value) > 1}
    for product in products:
        collisions = {key: value for key, value in shared.items() if product["page_id"] in value}
        if collisions:
            product["identity_status"] = "AMBIGUOUS"
            product["historical_flags"].append("SHARED_ID_ACROSS_DISTINCT_PAGES")
            product["shared_identity_links"] = collisions
    if alias_count != 9:
        raise ValueError("Recorded canonical alias count differs")
    return {
        "schema_version": 1,
        "kind": "sffwiki_product_quality_inventory",
        "mode": "AUDIT_PREPARATION + GITHUB_ONLY",
        "generated_at": generated_at,
        "source_commit": source_commit,
        "source_snapshot_checked_at": snapshot["execution"]["checked_at"],
        "source_sha256": hashes,
        "live_services_accessed": False,
        "new_product_ids_issued": 0,
        "excluded_test_page_ids": sorted(tests),
        "excluded_deleted_page_ids": sorted(deleted),
        "total_products": len(products),
        "identity_counts": dict(sorted(Counter(p["identity_status"] for p in products).items())),
        "recorded_canonical_migrations": 7,
        "recorded_alias_edges": alias_count,
        "products": products,
    }
