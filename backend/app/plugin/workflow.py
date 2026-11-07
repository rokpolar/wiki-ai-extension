"""Single-product checkpoints, Preview and derived Work progress. No model or wiki writes."""

import difflib
import json

from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.plugin import drafts as draft_service
from app.plugin import identity_aliases, store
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


def status(owner, product_id="", wiki_title="", wiki_cookies=None, *, draft_only=False):
    requested_product_id = product_id
    if not product_id:
        if not wiki_title:
            raise ValueError("product_id or wiki_title is required")
        raw_ids = store.product_ids_for_title(wiki_title, owner)
        with store.connect() as conn:
            web_ids = conn.execute(
                "SELECT DISTINCT product_id FROM document_publications "
                "WHERE owner=? AND page_title=? AND product_id IS NOT NULL",
                (owner, wiki_title),
            ).fetchall()
            raw_ids.extend(row["product_id"] for row in web_ids)
            ids = sorted(
                {identity_aliases.resolve(conn, owner, raw_id) for raw_id in raw_ids}
            )
        if len(ids) != 1:
            return {
                "state": "ambiguous" if ids else "not_started",
                "outcome": "review" if ids else None,
                "candidates": ids,
                "last_successful_step": None,
                "next_actions": ["select product_id" if ids else "save_product_record"],
            }
        product_id = ids[0]
    with store.connect() as conn:
        product_id = identity_aliases.resolve(conn, owner, product_id)
        lineage = identity_aliases.lineage_ids(conn, owner, product_id)
    alias_info = (
        {
            "canonical_product_id": product_id,
            "historical_product_ids": lineage[1:],
            "requested_product_id": requested_product_id or product_id,
        }
        if len(lineage) > 1
        else {}
    )
    record = store.get_product_record(product_id, owner)
    from app.plugin.publication_history import for_product

    published = for_product(owner, product_id, include_aliases=True)
    if not record:
        if published:
            return dict(
                product_id=product_id,
                state="published",
                outcome="published",
                last_successful_step="published",
                publications=published,
                publication=published[0],
                drafts=[],
                next_actions=["get_wiki_page before preparing another edit"],
                **alias_info,
            )
        return {
            "product_id": product_id,
            "state": "not_started",
            "outcome": None,
            "last_successful_step": None,
            "next_actions": ["save_product_record"],
            **alias_info,
        }
    if wiki_title and record["wiki_title"] and wiki_title != record["wiki_title"]:
        raise ValueError("product_title_conflict")
    drafts = store.product_drafts(product_id, owner)
    with store.connect() as conn:
        parents = {
            row["parent_draft_id"]
            for row in conn.execute(
                "SELECT v.parent_draft_id FROM draft_versions v JOIN drafts d ON d.draft_id=v.draft_id WHERE d.owner=?",
                (owner,),
            )
        }
    candidates = [
        d
        for d in drafts
        if d["record_hash"] == record["record_hash"]
        and d["status"] != "published"
        and d["draft_id"] not in parents
    ]
    result = {
        "product_id": product_id,
        "record": record["record"],
        "record_hash": record["record_hash"],
        "wiki_title": record["wiki_title"],
        "record_validation": normalize_record(record["record"]),
        "state": "draft_saved" if candidates else "record_saved",
        "last_successful_step": "draft_saved" if candidates else "record_saved",
        "outcome": None,
        "drafts": [
            {
                k: d[k]
                for k in (
                    "draft_id",
                    "page_title",
                    "mode",
                    "status",
                    "content_hash",
                    "base_revision_id",
                    "record_hash",
                )
            }
            for d in drafts
        ],
        "next_actions": ["complete_product_draft"] if candidates else ["save_wiki_draft"],
    }
    result["publications"] = published
    result.update(alias_info)
    current_publication = next(
        (
            p
            for p in published
            if record["record_hash"] in {p["record_hash"], p["settled_record_hash"]}
            or p.get("source") == "web_document"
            and p["published_at"] >= record["updated_at"]
        ),
        None,
    )
    if len(candidates) > 1:
        result.update(
            state="ambiguous",
            next_actions=["select draft_id from drafts; get_wiki_draft"],
            candidate_draft_ids=[d["draft_id"] for d in candidates],
        )
        return result
    unchanged = store.get_product_completion(owner, product_id)
    if not candidates and unchanged and unchanged["record_hash"] == record["record_hash"]:
        current = draft_service.get_page_snapshot(
            unchanged["wiki_title"], wiki_cookies=wiki_cookies
        )
        valid = (
            current.exists
            and current.revision_id == unchanged["wiki_revision_id"]
            and unchanged["policy_version"] == EDITORIAL_POLICY_VERSION
            and unchanged["schema_version"] == PRODUCT_SCHEMA_VERSION
        )
        result.update(
            state="wiki_compared" if valid else "record_saved",
            outcome="done" if valid else "review",
            last_successful_step="wiki_compared" if valid else "record_saved",
            completion=unchanged,
            next_actions=[] if valid else ["compare current wiki again"],
        )
        return result
    if candidates:
        draft = candidates[0]
        result["draft_id"] = draft["draft_id"]
        previous = store.get_completion(draft["draft_id"], owner)
        if (
            previous
            and previous["record_hash"] == record["record_hash"]
            and previous["content_hash"] == draft["content_hash"]
            and previous["policy_version"] == EDITORIAL_POLICY_VERSION
            and previous["schema_version"] == PRODUCT_SCHEMA_VERSION
        ):
            preview = draft_service.preview(draft, wiki_cookies=wiki_cookies)
            result["preview"] = preview
            if not preview["stale"]:
                result.update(
                    state=previous["last_successful_step"],
                    last_successful_step=previous["last_successful_step"],
                    outcome=previous["outcome"],
                    completion=previous,
                    next_actions=([] if draft_only else ["publish_wiki_draft"])
                    if previous["outcome"] == "draft_reported"
                    else ["resolve review items"],
                )
            else:
                result.update(
                    outcome="review",
                    stale=preview["stale"],
                    next_actions=["read current page and save a new draft"],
                )
    elif current_publication:
        result.update(
            state="published",
            last_successful_step="published",
            outcome="published",
            publication=current_publication,
            next_actions=["get_wiki_page before preparing another edit"],
        )
    return result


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
    stored = store.get_product_record(product_id, owner)
    draft = store.get_draft(draft_id, owner)
    link = store.draft_product(draft_id, owner)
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
            "next_actions": ["check_product_record"],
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
    store.save_completion(draft_id, owner, result)
    if success:
        from app.collection.work import saved

        saved(owner, product_id, draft_id, validated=True)
    return result


def complete_unchanged(
    owner, product_id, record_hash, wiki_revision_id, source_review=None, *, wiki_cookies=None
):
    """Record a current-page comparison with client evidence; create no Draft or wiki edit."""
    from app.products.linking import current_infobox

    stored = store.get_product_record(product_id, owner)
    if not stored or stored["record_hash"] != record_hash or not stored.get("wiki_title"):
        return {
            "outcome": "review",
            "error_code": "record_wiki_link_required",
            "next_actions": ["get_product_draft_status"],
        }
    normalized = normalize_record(stored["record"])
    if not normalized["ok"]:
        return {"outcome": "review", "error_code": "record_needs_review", "validation": normalized}
    source_review, _, review_warnings = optional_reviews(stored["record"], source_review)
    current = draft_service.get_page_snapshot(stored["wiki_title"], wiki_cookies=wiki_cookies)
    if (
        not current.exists
        or current.revision_id != wiki_revision_id
        or stored["wiki_revision_id"] != wiki_revision_id
    ):
        return {
            "outcome": "review",
            "error_code": "wiki_revision_conflict",
            "next_actions": ["read current wiki and compare again"],
        }
    actual = current_infobox(current.wikitext, normalized["template"])
    if revision_document_errors(current.wikitext, stored["record"], normalized):
        return {
            "outcome": "review",
            "error_code": "record_wiki_versions_differ",
            "next_actions": ["save an edit draft with the version sections"],
        }
    if any(
        actual.get(key, "").strip() != value.strip()
        for key, value in normalized["infobox_fields"].items()
        if not (
            key not in actual
            and (key == "정규화 사양" or (key == "문서 상태" and value == "production"))
        )
    ):
        return {
            "outcome": "review",
            "error_code": "record_wiki_facts_differ",
            "next_actions": ["save an edit draft with sourced corrections"],
        }
    result = {
        "product_id": product_id,
        "record_hash": record_hash,
        "draft_id": "",
        "outcome": "done",
        "last_successful_step": "wiki_compared",
        "wiki_title": current.page_title,
        "wiki_revision_id": current.revision_id,
        "policy_version": EDITORIAL_POLICY_VERSION,
        "schema_version": PRODUCT_SCHEMA_VERSION,
        "source_review": source_review,
        "claim_verification": "client_reviewed" if source_review else "unverified",
        "warnings": review_warnings,
        "server_source_verified": False,
        "next_actions": [],
    }
    store.save_product_completion(owner, result)
    return result
