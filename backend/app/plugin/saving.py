"""Shared Record and Draft saving use cases; no MCP registration or host state."""

from __future__ import annotations

import sqlite3
from typing import Literal

from app.content.patches import apply_section_patches
from app.content.template_fields import filter_ai_fields
from app.content.wikitext import generate_wikitext
from app.integrations.mediawiki import find_representative_image_param, get_template_data
from app.integrations.mediawiki.revisions import get_page_snapshot
from app.plugin import automation, draft_management, publication_store, store
from app.plugin import drafts as draft_service
from app.products.linking import (
    current_infobox,
    matches_record_identity,
    revision_document_errors,
    stale_status,
)
from app.products.record import infobox_hash, normalize_record
from app.services.wiki_inputs import allowed_template as _allowed_template
from app.services.wiki_inputs import required_title as _required_title


def save_draft(
    principal,
    wiki_cookies,
    page_title: str,
    mode: Literal["new", "edit"],
    template_name: str = "",
    fields: dict[str, str] | None = None,
    body_wikitext: str = "",
    full_wikitext: str = "",
    base_revision_id: int | None = None,
    related: list[dict] | None = None,
    sources: list[dict] | None = None,
    image_filenames: list[str] | None = None,
    product_id: str = "",
    record_hash: str = "",
    idempotency_key: str = "",
    patches: list[dict] | None = None,
    source_draft_id: str = "",
    expected_content_hash: str = "",
) -> dict:
    """Store a draft on the server and validate it. Nothing is written to the wiki.

    mode=new builds the page from template_name, fields, and body_wikitext.
    mode=edit takes full_wikitext and base_revision_id from the latest get_wiki_page.
    related lists {title, relation_type, evidence}; links without both are rejected.
    Deterministic checks do not verify that claims match their sources; review_items
    lists what still needs a human or model review.
    """
    publication_store.bind_owner(principal)
    title = _required_title(page_title)
    parent = draft_management.require_draft(principal, source_draft_id) if source_draft_id else None
    if parent:
        if parent["content_hash"] != expected_content_hash or parent["page_title"] != title:
            return {"saved": False, "error_code": "draft_version_conflict", "outcome": "review"}
        old_link = store.draft_product(parent["draft_id"], parent["owner"])
        if old_link:
            if product_id and product_id != old_link["product_id"]:
                return {
                    "saved": False,
                    "error_code": "product_draft_identity_conflict",
                    "outcome": "review",
                }
            product_id = product_id or old_link["product_id"]
            record_hash = record_hash or old_link["record_hash"] or ""
        related = related if related is not None else parent["refs"].get("related")
        sources = sources if sources is not None else parent["refs"].get("sources")
        image_filenames = (
            image_filenames if image_filenames is not None else parent["refs"].get("images")
        )
    owner = parent["owner"] if parent else principal.username
    templatedata = None
    image_param = None
    template = None
    edit_policy = "preserve"
    if patches is not None and (mode != "edit" or full_wikitext.strip()):
        raise ValueError("patches requires mode=edit and cannot be combined with full_wikitext")
    if mode == "new":
        template = _allowed_template(template_name or (parent["template_name"] if parent else ""))
        templatedata = get_template_data(template)
        image_param = find_representative_image_param(templatedata)
        clean_fields = filter_ai_fields(fields or {}, templatedata)
        wikitext = (
            full_wikitext
            if parent and full_wikitext.strip()
            else generate_wikitext(template, clean_fields, body_wikitext.strip())
        )
        if parent and full_wikitext.strip():
            fields = current_infobox(wikitext, template)
        base_text = ""
        base_revision = None
    else:
        if base_revision_id is None or (not full_wikitext.strip() and patches is None):
            raise ValueError("mode=edit에는 full_wikitext와 base_revision_id가 필요합니다.")
        current = get_page_snapshot(title, wiki_cookies=wiki_cookies)
        if not current.exists:
            raise ValueError(f"문서 '{title}'가 없습니다. mode=new를 쓰세요.")
        if current.revision_id != base_revision_id:
            raise ValueError("문서가 그 사이 바뀌었습니다. get_wiki_page로 다시 읽으세요.")
        wikitext = (
            apply_section_patches(current.wikitext, base_revision_id, patches)
            if patches is not None
            else full_wikitext.strip()
        )
        base_text = current.wikitext
        base_revision = base_revision_id
    if product_id:
        linked = store.get_product_record(product_id, owner)
        if not linked or linked["record_hash"] != record_hash:
            return {
                "saved": False,
                "error_code": "record_version_conflict",
                "outcome": "review",
                "next_actions": ["get_product_draft_status"],
            }
        record_validation = normalize_record(linked["record"])
        if not record_validation["ok"]:
            return {
                "saved": False,
                "error_code": "record_needs_review",
                "outcome": "review",
                "validation": record_validation,
            }
        expected_template = record_validation["template"]
        if template and template.casefold() != expected_template.casefold():
            return {
                "saved": False,
                "error_code": "product_template_conflict",
                "outcome": "review",
            }
        if not matches_record_identity(wikitext, linked["record"], record_validation):
            return {
                "saved": False,
                "error_code": "product_draft_identity_conflict",
                "outcome": "review",
            }
        if mode == "edit" and automation.can_replace(principal, title, linked["record"]):
            edit_policy = "replace_product"
        revision_errors = revision_document_errors(wikitext, linked["record"], record_validation)
        if revision_errors:
            return {
                "saved": False,
                "outcome": "review",
                "error_code": revision_errors[0]["code"],
                "errors": revision_errors,
                "next_actions": ["keep only common facts in the infobox"],
            }
    try:
        draft = draft_service.build_and_validate(
            owner=owner,
            page_title=title,
            mode=mode,
            wikitext=wikitext,
            template_name=template,
            image_param=image_param,
            base_revision_id=base_revision,
            base_wikitext=base_text,
            templatedata=templatedata,
            fields=fields if mode == "new" else None,
            related=related,
            sources=sources,
            image_refs=image_filenames,
            product_id=product_id,
            record_hash=record_hash,
            idempotency_key=idempotency_key,
            patches=patches,
            source_draft_id=source_draft_id,
            expected_content_hash=expected_content_hash,
            edit_policy=edit_policy,
        )
    except ValueError as exc:
        return {
            "saved": False,
            "outcome": "review",
            "error_code": str(exc),
            "next_actions": ["get_product_draft_status"],
        }
    except sqlite3.Error:
        return {
            "saved": False,
            "outcome": "blocked",
            "error_code": "storage_error",
            "retryable": True,
        }
    keys = ("draft_id", "page_title", "mode", "status", "content_hash", "base_revision_id")
    if product_id:
        from app.collection.work import saved

        saved(owner, product_id, draft["draft_id"])
    return {
        **{key: draft[key] for key in keys},
        "validation": draft["validation"],
        "saved": True,
        "already": draft.get("already", False),
        "product_id": product_id or None,
        "record_hash": record_hash or None,
        "source_draft_id": source_draft_id or None,
    }


def save_record(
    owner,
    wiki_cookies,
    record: dict,
    wiki_title: str = "",
    expected_record_hash: str = "",
    idempotency_key: str = "",
    expected_wiki_revision_id: int | None = None,
    confirmed_specs: list | None = None,
    observations: list | None = None,
) -> dict:
    """Validate/save one product. Changed existing records require check_product_record's hash.

    confirmed_specs fills only current gaps that cite a known source. Unsupported optional
    facts are retained. Retries return the same stored checkpoint;
    a reused idempotency_key with different content is an explicit conflict.
    """
    if confirmed_specs:
        from app.products.spec_gaps import apply_confirmed_specs

        record, report = apply_confirmed_specs(record, confirmed_specs, observations)
        if report["rejected"]:
            return {
                "saved": False,
                "outcome": "review",
                "error_code": "unconfirmed_spec",
                "stage": "spec_supplement",
                "retryable": False,
                "checkpoint": None,
                "next_action": "send only sourced values for current gaps",
                "rejected": report["rejected"],
                "spec_diagnosis": report["diagnosis"],
            }
    normalized = normalize_record(record)
    if not normalized["ok"]:
        return {"saved": False, **normalized, "outcome": "review"}
    existing = store.get_product_record(record["product_id"], owner)
    revision = live_hash = None
    title = wiki_title.strip() or None
    if existing and existing.get("wiki_title"):
        current = get_page_snapshot(existing["wiki_title"], wiki_cookies=wiki_cookies)
        stale = stale_status(existing, current)
        if stale["stale"] and (
            expected_wiki_revision_id != current.revision_id
            or expected_record_hash != existing["record_hash"]
        ):
            return {
                "saved": False,
                "outcome": "review",
                "error_code": "record_stale",
                "reason": stale["reason"],
                "next_action": "read current wiki and reconcile record before updating linkage",
            }
    if (
        existing
        and existing.get("wiki_title")
        and expected_wiki_revision_id is not None
        and not title
    ):
        title = existing["wiki_title"]
    if title:
        snapshot = get_page_snapshot(title, wiki_cookies=wiki_cookies)
        if (
            expected_wiki_revision_id is not None
            and snapshot.revision_id != expected_wiki_revision_id
        ):
            return {"saved": False, "outcome": "review", "error_code": "wiki_revision_conflict"}
        if snapshot.exists:
            revision = snapshot.revision_id
            live_hash = infobox_hash(current_infobox(snapshot.wikitext, normalized["template"]))
    try:
        saved = store.save_product_record(
            owner,
            normalized["normalized_record"],
            wiki_title=title,
            wiki_revision_id=revision,
            infobox_hash=live_hash,
            expected_record_hash=expected_record_hash,
            idempotency_key=idempotency_key,
        )
        from app.collection.work import saved as work_saved

        if saved.get("saved"):
            work_saved(owner, record["product_id"])
        return {**normalized, **saved}
    except ValueError as exc:
        return {
            "saved": False,
            "outcome": "review",
            "error_code": str(exc),
            "next_action": "get_product_draft_status",
        }
    except sqlite3.Error:
        return {
            "saved": False,
            "outcome": "blocked",
            "error_code": "storage_error",
            "retryable": True,
        }
