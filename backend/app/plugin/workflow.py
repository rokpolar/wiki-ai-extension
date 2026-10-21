"""Single-product checkpoints with no model, collection, Work queue, or publication calls."""

import difflib
import json

from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.plugin import drafts as draft_service
from app.plugin import store
from app.policy.eligibility import case_record_eligibility
from app.products.linking import revision_document_errors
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


def status(owner, product_id="", wiki_title="", wiki_cookies=None):
    if not product_id:
        if not wiki_title:
            raise ValueError("product_id or wiki_title is required")
        ids = store.product_ids_for_title(wiki_title, owner)
        if len(ids) != 1:
            return {
                "state": "ambiguous" if ids else "not_started",
                "outcome": "review" if ids else None,
                "candidates": ids,
                "last_successful_step": None,
                "next_actions": ["select product_id" if ids else "save_product_record"],
            }
        product_id = ids[0]
    record = store.get_product_record(product_id, owner)
    if not record:
        return {
            "product_id": product_id,
            "state": "not_started",
            "outcome": None,
            "last_successful_step": None,
            "next_actions": ["save_product_record"],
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
    published = [d for d in drafts if d["status"] == "published" and d["published_revision_id"]]
    result["publications"] = [
        {
            "draft_id": d["draft_id"],
            "content_hash": d["content_hash"],
            "record_hash": d["record_hash"],
            "published_revision_id": d["published_revision_id"],
        }
        for d in published
    ]
    if len(candidates) > 1:
        result.update(
            state="ambiguous",
            next_actions=["select draft_id from drafts; get_wiki_draft"],
            candidate_draft_ids=[d["draft_id"] for d in candidates],
        )
        return result
    if not candidates and published:
        result.update(
            state="published",
            last_successful_step="published",
            outcome="published",
            publication=store.get_publication(published[0]["draft_id"]),
            next_actions=["get_wiki_page before preparing another edit"],
        )
        return result
    unchanged = store.get_product_completion(owner, product_id)
    if unchanged and unchanged["record_hash"] == record["record_hash"]:
        current = draft_service.get_page_snapshot(
            unchanged["wiki_title"], wiki_cookies=wiki_cookies
        )
        valid = (
            current.revision_id == unchanged["wiki_revision_id"]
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
            and previous["policy_version"] == EDITORIAL_POLICY_VERSION
            and previous["schema_version"] == PRODUCT_SCHEMA_VERSION
        ):
            preview = draft_service.preview(draft, wiki_cookies=wiki_cookies)
            if not preview["stale"]:
                result.update(
                    state=previous["last_successful_step"],
                    last_successful_step=previous["last_successful_step"],
                    outcome=previous["outcome"],
                    completion=previous,
                    next_actions=["publish_wiki_draft"]
                    if previous["outcome"] == "draft_reported"
                    else ["resolve review items"],
                )
            else:
                result.update(
                    outcome="review",
                    stale=preview["stale"],
                    next_actions=["read current page and save a new draft"],
                )
    return result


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
    known = {
        s["source_id"]
        for s in stored["record"].get("sources", [])
        if isinstance(s, dict) and "source_id" in s
    }

    def evidence_valid(e):
        return (
            isinstance(e, dict)
            and isinstance(e.get("evidence"), str)
            and bool(e["evidence"].strip())
            and isinstance(e.get("source_ids"), list)
            and bool(e["source_ids"])
            and all(isinstance(i, str) and i in known for i in e["source_ids"])
            and e.get("scope", "claims") in {"claims", "sff_fit"}
        )

    source_review = source_review or []
    reviews = reviews or []
    if (
        not isinstance(source_review, list)
        or not isinstance(reviews, list)
        or any(not evidence_valid(e) for e in [*source_review, *reviews])
    ):
        return {
            "outcome": "review",
            "error_code": "invalid_review_evidence",
            "next_actions": ["supply evidence and existing source_ids"],
            "last_successful_step": "draft_saved",
        }
    issues = {i["issue_id"]: i for i in preview["validation"]["review_items"]}
    resolutions = {}
    for entry in reviews:
        issue = issues.get(entry.get("issue_id"))
        if not issue:
            return {
                "outcome": "review",
                "error_code": "unknown_review_item",
                "last_successful_step": "draft_saved",
            }
        # Source evidence cannot authorize an out-of-scope rewrite.
        if issue["code"] != "broad_rewrite":
            resolutions[entry["issue_id"]] = entry
    unresolved = [i for key, i in issues.items() if key not in resolutions]
    record = stored["record"]
    eligibility = {"status": "eligible", "reason": "Client reviewed sourced component fit"}
    if record["category"] == "case":
        eligibility = case_record_eligibility(record)
    elif not any(e.get("scope") == "sff_fit" for e in source_review):
        eligibility = {
            "status": "review",
            "reason": "Sourced component SFF-fit evidence not recorded",
        }
    success = (
        normalized["ok"]
        and preview["validation"]["ok"]
        and not preview["stale"]
        and not unresolved
        and not revision_errors
        and any(e.get("scope", "claims") == "claims" for e in source_review)
        and eligibility["status"] == "eligible"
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
        "eligibility": eligibility,
        "revision_errors": revision_errors,
        "review_items": [
            {
                **i,
                "status": "resolved" if k in resolutions else "unresolved",
                "verification": "client_reviewed" if k in resolutions else "unverified",
            }
            for k, i in issues.items()
        ],
        "source_review": source_review,
        "review_evidence": reviews,
        "claim_verification": "client_reviewed" if source_review else "unverified",
        "server_source_verified": False,
        "next_actions": []
        if success
        else ["resolve errors, stale revision, or concrete review/evidence gaps"],
    }
    store.save_completion(draft_id, owner, result)
    return result


def complete_unchanged(
    owner, product_id, record_hash, wiki_revision_id, source_review, *, wiki_cookies=None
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
    known = {s["source_id"] for s in stored["record"].get("sources", [])}
    if (
        not isinstance(source_review, list)
        or not source_review
        or any(
            not isinstance(e, dict)
            or not e.get("evidence")
            or not isinstance(e.get("source_ids"), list)
            or not e["source_ids"]
            or any(s not in known for s in e["source_ids"])
            for e in source_review
        )
    ):
        return {"outcome": "review", "error_code": "invalid_review_evidence"}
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
        "claim_verification": "client_reviewed",
        "server_source_verified": False,
        "next_actions": [],
    }
    store.save_product_completion(owner, result)
    return result
