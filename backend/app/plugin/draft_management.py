"""Private draft reads, readiness and immutable revalidation versions. No publication calls."""

from __future__ import annotations

from urllib.parse import urlencode

import mwparserfromhell

from app.core.config import settings
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.integrations.mediawiki import find_representative_image_param, get_template_data
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.urls import edit_url, page_url
from app.plugin import automation, drafts, publication_store, store, wiki_drafts, workflow
from app.plugin.principal import DraftPrincipal
from app.products.linking import current_infobox, matches_record_identity, revision_document_errors
from app.products.record import normalize_record


def management_url(draft_id: str, approval_request_id: str = "") -> str:
    origin = (settings.MW_PUBLIC_URL or settings.PLUGIN_PUBLIC_URL).rstrip("/")
    # MW_PUBLIC_URL may include a MediaWiki script path; the app base is absolute.
    from urllib.parse import urlsplit

    parsed = urlsplit(origin)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    query = {"draft_id": draft_id}
    if approval_request_id:
        query["approval_request_id"] = approval_request_id
    return f"{origin}{settings.ai_extension_base_path}/mcp-drafts?{urlencode(query)}"


def require_draft(principal: DraftPrincipal, draft_id: str) -> dict:
    draft = publication_store.draft_for(principal, draft_id.strip())
    if not draft:
        raise ValueError("draft_not_found")
    return draft


def readiness(
    draft: dict, principal: DraftPrincipal, wiki_cookies: dict, expected_hash: str = ""
) -> dict:
    approval = publication_store.approval_status(draft, principal)
    automatic = automation.authorized_draft(draft, principal)
    base = {
        "ready": False,
        "validation_errors": draft["validation"].get("errors", []),
        "review_items": draft["validation"].get("review_items", []),
        "stale": False,
        "stale_reason": None,
        "approval_required": approval["status"] != "approved" and not automatic,
        "automatic_edit_publication": automatic,
        "approval_available": True if settings.PLUGIN_WEB_APPROVAL_ENABLED else None,
        "approval_status": approval["status"],
        "approval_channel": "automation_policy" if automatic else approval["channel"],
        "publication_target": draft["page_title"],
        "expected_content_hash": draft["content_hash"],
        "current_revision_id": None,
        "error_code": None,
        "next_action": "publish_wiki_draft",
        "current_policy_version": EDITORIAL_POLICY_VERSION,
        "current_schema_version": PRODUCT_SCHEMA_VERSION,
    }
    if (expected_hash and expected_hash != draft["content_hash"]) or drafts.content_hash(
        draft["wikitext"]
    ) != draft["content_hash"]:
        return {**base, "error_code": "hash_mismatch", "next_action": "get_wiki_draft"}
    publication = store.get_publication(draft["draft_id"])
    if (
        publication
        and isinstance(publication["revision_id"], int)
        and publication["revision_id"] > 0
        and publication["content_hash"] == draft["content_hash"]
    ):
        return {
            **base,
            "ready": True,
            "approval_required": False,
            "already_published": True,
            "current_revision_id": publication["revision_id"],
            "next_action": None,
        }
    try:
        snapshot = drafts.get_page_snapshot(draft["page_title"], wiki_cookies=wiki_cookies)
    except WikiApiError:
        return {
            **base,
            "stale": None,
            "error_code": "wiki_unavailable",
            "next_action": "get_wiki_draft",
        }
    base["current_revision_id"] = snapshot.revision_id
    reason = drafts._stale_reason(draft, snapshot)
    if reason:
        return {
            **base,
            "stale": True,
            "stale_reason": reason,
            "error_code": "stale",
            "next_action": "revalidate_wiki_draft"
            if reason == "policy_or_schema_changed"
            else "read current wiki and prepare a new version",
        }
    if not draft["validation"].get("ok", False):
        return {**base, "error_code": "validation_failed", "next_action": "get_wiki_draft"}
    link = store.draft_product(draft["draft_id"], draft["owner"])
    if link:
        record = store.get_product_record(link["product_id"], draft["owner"])
        if not record or not link["record_hash"]:
            return {
                **base,
                "error_code": "record_comparison_required",
                "next_action": "check_product_record",
            }
        if record["record_hash"] != link["record_hash"]:
            return {
                **base,
                "stale": True,
                "stale_reason": "record_changed",
                "error_code": "record_version_conflict",
                "next_action": "check_product_record",
            }
        normalized = normalize_record(record["record"])
        if not normalized["ok"]:
            return {
                **base,
                "error_code": "record_needs_review",
                "next_action": "check_product_record",
            }
        if not matches_record_identity(draft["wikitext"], record["record"], normalized):
            return {
                **base,
                "error_code": "product_draft_identity_conflict",
                "next_action": "save_wiki_draft",
            }
        revision_errors = revision_document_errors(draft["wikitext"], record["record"], normalized)
        if revision_errors:
            return {
                **base,
                "error_code": revision_errors[0]["code"],
                "validation_errors": revision_errors,
                "next_action": "save_wiki_draft",
            }
    # Current revision, Record and structural validation above are the publication
    # checks. A separate client-written review/completion is optional audit metadata.
    base["review_items"] = []
    return {**base, "ready": True}


def detail(principal: DraftPrincipal, draft_id: str, wiki_cookies: dict) -> dict:
    draft = require_draft(principal, draft_id)
    ready = readiness(draft, principal, wiki_cookies)
    link = store.draft_product(draft_id, draft["owner"])
    record = store.get_product_record(link["product_id"], draft["owner"]) if link else None
    template = draft["template_name"]
    if not template:
        nodes = mwparserfromhell.parse(draft["wikitext"]).filter_templates(recursive=False)
        template = str(nodes[0].name).strip() if nodes else ""
    infobox = current_infobox(draft["wikitext"], template) if template else {}
    normalized = normalize_record(record["record"]) if record else None
    infobox_text = (
        next(
            (
                str(node)
                for node in mwparserfromhell.parse(draft["wikitext"]).filter_templates(
                    recursive=False
                )
                if str(node.name).strip().split(":")[-1].casefold() == template.casefold()
            ),
            "",
        )
        if template
        else ""
    )
    fingerprint = store.digest(publication_store.binding(draft, principal))
    with store.connect() as conn:
        versions = conn.execute(
            """WITH RECURSIVE ancestors(id) AS (SELECT ? UNION SELECT v.parent_draft_id FROM draft_versions v JOIN ancestors x ON v.draft_id=x.id), family(id) AS (SELECT id FROM ancestors WHERE id NOT IN (SELECT draft_id FROM draft_versions) UNION SELECT v.draft_id FROM draft_versions v JOIN family f ON v.parent_draft_id=f.id)
            SELECT d.draft_id,v.parent_draft_id,d.updated_at,d.policy_version,d.status FROM family f JOIN drafts d ON d.draft_id=f.id LEFT JOIN draft_versions v ON v.draft_id=d.draft_id WHERE d.owner=? ORDER BY d.updated_at DESC,d.draft_id DESC""",
            (draft_id, draft["owner"]),
        ).fetchall()
        pending = conn.execute(
            "SELECT approval_id FROM draft_approvals WHERE draft_id=? AND account_id=? AND binding_hash=? AND channel='web' AND status='pending' AND expires_at>strftime('%s','now') ORDER BY created_at DESC LIMIT 1",
            (draft_id, principal.account_id, fingerprint),
        ).fetchone()
    return {
        **draft,
        "storage_backend": "mediawiki" if draft["refs"].get("native_draft") else "legacy",
        "visibility": "public" if draft["refs"].get("native_draft") else "private",
        "native_draft": draft["refs"].get("native_draft"),
        "product_id": link["product_id"] if link else None,
        "record_hash": link["record_hash"] if link else None,
        "product_record": record,
        "infobox_original": infobox,
        "infobox_wikitext": infobox_text,
        "normalized_fields": normalized.get("infobox_fields") if normalized else infobox,
        "spec_diagnosis": normalized.get("spec_diagnosis") if normalized else None,
        "validation_snapshot": {
            "missing_fields": draft["validation"].get("missing_fields", []),
            "policy_version": draft["policy_version"],
            "schema_version": draft["schema_version"],
            "note": "저장된 validation.missing_fields이며 현재 사양 진단이 아니다.",
        },
        "sources": draft["refs"].get("sources", []),
        "record_sources": record["record"].get("sources", []) if record else [],
        "record_candidates": []
        if record
        else [
            candidate
            for product in store.product_ids_for_title(draft["page_title"], draft["owner"])
            if (candidate := store.get_product_record(product, draft["owner"]))
        ],
        "publish_readiness": ready,
        "stale": ready["stale"],
        "stale_reason": ready["stale_reason"],
        "approval": publication_store.approval_status(draft, principal),
        "publication": store.get_publication(draft_id),
        "versions": [dict(row) for row in versions],
        "publication_attempt": _attempt_summary(
            publication_store.active_attempt(draft_id, principal)
        ),
        "completion": store.get_completion(draft_id, draft["owner"]),
        "approval_request_id": pending["approval_id"] if pending else None,
        "management_url": management_url(draft_id),
        "edit_url": edit_url(draft["page_title"]),
        "page_url": page_url(draft["page_title"]),
        "status": "stale"
        if ready["stale"]
        else "approval_required"
        if draft["status"] == "awaiting_approval" and ready["approval_status"] == "legacy_unknown"
        else draft["status"],
    }


def _mark_revalidation(response, owner, product_id=""):
    """Revalidation re-checks policy only; show the current gaps without filling them."""
    record = store.get_product_record(product_id, owner) if product_id else None
    diagnosis = normalize_record(record["record"]).get("spec_diagnosis") if record else None
    return {
        **response,
        "specification_updated": False,
        "spec_diagnosis": diagnosis,
        "note": "재검증은 원문을 유지한 정책 재검증이다. 사양을 보완하지 않았다.",
    }


def _attempt_summary(attempt):
    return (
        {
            key: attempt[key]
            for key in ("attempt_id", "status", "revision_id", "error_code", "submitted_at")
        }
        if attempt
        else None
    )


def revalidate(
    principal: DraftPrincipal,
    draft_id: str,
    expected_content_hash: str,
    wiki_cookies: dict,
    idempotency_key: str = "",
    template_data_loader=None,
    product_id: str = "",
    record_hash: str = "",
) -> dict:
    parent = require_draft(principal, draft_id)
    if expected_content_hash != parent["content_hash"]:
        raise ValueError("draft_version_conflict")
    native_ref = parent["refs"].get("native_draft")
    native = (
        wiki_drafts.get_page_snapshot(native_ref["page_title"], wiki_cookies=wiki_cookies)
        if native_ref
        else None
    )
    if native and (not native.exists or native.page_title != native_ref["page_title"]):
        raise ValueError("native_draft_missing")
    text = native.wikitext if native else parent["wikitext"]
    fingerprint = store.digest(
        {
            "draft_id": draft_id,
            "content_hash": expected_content_hash,
            "policy_version": EDITORIAL_POLICY_VERSION,
            "schema_version": PRODUCT_SCHEMA_VERSION,
            "product_id": product_id,
            "record_hash": record_hash,
            **({"native_revision_id": native.revision_id} if native else {}),
        }
    )
    if checkpoint := store.request_checkpoint(
        parent["owner"], "revalidate", idempotency_key, fingerprint
    ):
        child = require_draft(principal, checkpoint["draft_id"])
        return _mark_revalidation(
            {
                **checkpoint,
                "content_hash": child["content_hash"],
                "validation": child["validation"],
                "already": True,
            },
            parent["owner"],
            product_id,
        )
    if parent["status"] == "published":
        raise ValueError("published_draft_immutable")
    current = drafts.get_page_snapshot(parent["page_title"], wiki_cookies=wiki_cookies)
    if (
        parent["mode"] == "new"
        and current.exists
        or parent["mode"] == "edit"
        and (not current.exists or current.revision_id != parent["base_revision_id"])
    ):
        raise ValueError("stale_draft")
    link = store.draft_product(draft_id, parent["owner"])
    if link and product_id and product_id != link["product_id"]:
        raise ValueError("product_draft_identity_conflict")
    product = product_id or (link["product_id"] if link else "")
    edit_policy = "preserve"
    expected_record = record_hash or (link["record_hash"] or "" if link else "")
    if product:
        record = store.get_product_record(product, parent["owner"])
        if not expected_record or not record or record["record_hash"] != expected_record:
            raise ValueError("record_comparison_required")
        normalized = normalize_record(record["record"])
        if not normalized["ok"]:
            raise ValueError("record_needs_review")
        if not matches_record_identity(text, record["record"], normalized):
            raise ValueError("product_draft_identity_conflict")
        if revision_document_errors(text, record["record"], normalized):
            raise ValueError("revision_sections_required")
        if native and text != parent["wikitext"]:
            from app.products.infobox import template_params

            actual = current_infobox(text, normalized["template"])
            before = current_infobox(parent["wikitext"], normalized["template"])
            if any(
                actual.get(key, "").strip() != before.get(key, "").strip()
                and actual.get(key, "").strip() != normalized["infobox_fields"].get(key, "").strip()
                for key in template_params(record["record"]["category"])
                if key not in {"정규화 사양", "문서 상태", "이름", "제조사", "사진"}
            ):
                raise ValueError("record_comparison_required")
        if parent["mode"] == "edit" and automation.can_replace(
            principal, parent["page_title"], record["record"]
        ):
            edit_policy = "replace_product"
    if (
        parent["policy_version"] == EDITORIAL_POLICY_VERSION
        and drafts.content_hash(text) == parent["content_hash"]
        and (not native or native.revision_id == native_ref["revision_id"])
        and parent["schema_version"] == PRODUCT_SCHEMA_VERSION
        and parent["refs"].get("edit_policy", "preserve") == edit_policy
        and (
            not product
            or link
            and link["product_id"] == product
            and link["record_hash"] == expected_record
        )
    ):
        response = {
            "draft_id": draft_id,
            "source_draft_id": draft_id,
            "already": True,
            "saved": True,
            "content_hash": parent["content_hash"],
            "validation": parent["validation"],
        }
        response = _mark_revalidation(response, parent["owner"], product)
        store.request_checkpoint(
            parent["owner"], "revalidate", idempotency_key, fingerprint, response
        )
        return response
    template = parent["template_name"]
    nodes = mwparserfromhell.parse(text).filter_templates(recursive=False)
    if not template and nodes:
        template = str(nodes[0].name).strip()
    templatedata = (template_data_loader or get_template_data)(template) if template else None
    publication_store.bind_owner(principal, parent["owner"])
    child = drafts.build_and_validate(
        owner=parent["owner"],
        page_title=parent["page_title"],
        mode=parent["mode"],
        wikitext=text,
        template_name=template,
        image_param=find_representative_image_param(templatedata) if templatedata else None,
        base_revision_id=parent["base_revision_id"],
        base_wikitext=current.wikitext if parent["mode"] == "edit" else "",
        templatedata=templatedata,
        fields=current_infobox(text, template) if template else None,
        related=parent["refs"].get("related"),
        sources=parent["refs"].get("sources"),
        image_refs=parent["refs"].get("images"),
        product_id=product,
        record_hash=expected_record,
        idempotency_key=idempotency_key,
        source_draft_id=draft_id,
        expected_content_hash=expected_content_hash,
        edit_policy=edit_policy,
    )
    if native:
        wiki_drafts.bind_checkpoint(child, native)
        wiki_drafts.assert_current(
            store.get_draft(child["draft_id"], parent["owner"]), wiki_cookies
        )
    response = {
        "saved": True,
        "draft_id": child["draft_id"],
        "source_draft_id": draft_id,
        "content_hash": child["content_hash"],
        "validation": child["validation"],
        "already": child.get("already", False),
        "record_hash": expected_record or None,
    }
    response = _mark_revalidation(response, parent["owner"], product)
    store.request_checkpoint(parent["owner"], "revalidate", idempotency_key, fingerprint, response)
    previous = store.get_completion(draft_id, parent["owner"])
    if (
        previous
        and product
        and child["content_hash"] == parent["content_hash"]
        and previous.get("record_hash") == expected_record
        and previous.get("content_hash") == child["content_hash"]
    ):
        result = workflow.complete(
            parent["owner"],
            product,
            child["draft_id"],
            expected_record,
            child["content_hash"],
            source_review=previous.get("source_review"),
            reviews=previous.get("review_evidence"),
            wiki_cookies=wiki_cookies,
        )
        result["review_carried_from"] = draft_id
        store.save_completion(child["draft_id"], parent["owner"], result)
    return response
