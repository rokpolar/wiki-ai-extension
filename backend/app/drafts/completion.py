"""Private draft completion and record comparisons, independent of collection."""

import difflib
import json

import app.drafts.store as draft_store
import app.products.records as record_store
import app.storage.draft_rows as draft_rows
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.drafts import service as draft_service
from app.products.linking import revision_document_errors
from app.products.normalize import identity_key
from app.products.record import normalize_record


def record_diff(before, after):
    return "\n".join(
        difflib.unified_diff(
            json.dumps(before, ensure_ascii=False, sort_keys=True, indent=2).splitlines(),
            json.dumps(after, ensure_ascii=False, sort_keys=True, indent=2).splitlines(),
            fromfile="stored record",
            tofile="proposed record",
            lineterm="",
        )
    )


def optional_reviews(record, source_review=None, reviews=None):
    """Optional audit notes never gate publication or claim independent verification."""
    known = {s["source_id"]: s for s in record.get("sources", [])}
    warnings = []

    def accepted(entries):
        if entries is None:
            return []
        if not isinstance(entries, list):
            warnings.append(
                {"code": "optional_review_ignored", "severity": "warning", "status": "non_blocking"}
            )
            return []
        valid = []
        for entry in entries:
            if isinstance(entry, dict) and entry.get("scope") == "sff_fit":
                continue  # Retired compatibility input, never an eligibility check.
            if (
                isinstance(entry, dict)
                and isinstance(entry.get("evidence"), str)
                and entry["evidence"].strip()
                and isinstance(entry.get("source_ids"), list)
                and entry["source_ids"]
                and all(isinstance(i, str) and i in known for i in entry["source_ids"])
                and all(
                    known[i].get("read_status") != "failed"
                    and identity_key(known[i]["applies_to"]["model"])
                    == identity_key(record["model"])
                    for i in entry["source_ids"]
                )
            ):
                valid.append(entry)
            else:
                warnings.append(
                    {
                        "code": "optional_review_ignored",
                        "severity": "warning",
                        "status": "non_blocking",
                    }
                )
        return valid

    return accepted(source_review), accepted(reviews), warnings


def complete(
    owner,
    product_id,
    draft_id,
    record_hash,
    content_hash,
    *,
    source_review=None,
    reviews=None,
    wiki_cookies=None,
):
    stored = record_store.get_product_record(product_id, owner)
    draft = draft_rows.get_draft(draft_id, owner)
    link = draft_rows.draft_product(draft_id, owner)
    if not stored or not draft or not link or link["product_id"] != product_id:
        return {
            "outcome": "review",
            "error_code": "product_draft_link_missing",
            "next_actions": ["get_product_draft_status"],
            "last_successful_step": "record_saved" if stored else None,
        }
    if (
        not record_hash
        or stored["record_hash"] != record_hash
        or link["record_hash"] != record_hash
        or draft["content_hash"] != content_hash
        or draft_service.content_hash(draft["wikitext"]) != content_hash
    ):
        return {
            "outcome": "review",
            "error_code": "checkpoint_hash_conflict",
            "next_actions": ["get_product_draft_status"],
            "last_successful_step": "draft_saved",
        }
    normalized = normalize_record(stored["record"])
    if not normalized["ok"]:
        return {
            "outcome": "review",
            "error_code": "record_needs_review",
            "validation": normalized,
            "last_successful_step": "draft_saved",
            "next_actions": ["get_product_draft_status", "prepare_document"],
        }
    preview = draft_service.preview(draft, wiki_cookies=wiki_cookies)
    revision_errors = revision_document_errors(draft["wikitext"], stored["record"], normalized)
    source_review, reviews, review_warnings = optional_reviews(
        stored["record"], source_review, reviews
    )
    success = (
        normalized["ok"]
        and preview["validation"]["ok"]
        and not preview["stale"]
        and not revision_errors
    )
    result = {
        "product_id": product_id,
        "draft_id": draft_id,
        "record_hash": record_hash,
        "content_hash": content_hash,
        "outcome": "draft_reported" if success else "review",
        "last_successful_step": "preview_verified"
        if normalized["ok"] and preview["validation"]["ok"] and not preview["stale"]
        else "draft_saved",
        "policy_version": EDITORIAL_POLICY_VERSION,
        "schema_version": PRODUCT_SCHEMA_VERSION,
        "preview": preview,
        "revision_errors": revision_errors,
        "review_items": [],
        "warnings": review_warnings,
        "source_review": source_review,
        "review_evidence": reviews,
        "claim_verification": "client_reviewed" if source_review else "unverified",
        "server_source_verified": False,
        "next_actions": [] if success else ["resolve validation errors or revision conflicts"],
    }
    draft_store.save_completion(draft_id, owner, result)
    return result
