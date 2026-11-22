"""Private draft saving use cases; no MCP registration or collection state."""

from __future__ import annotations

import sqlite3
from typing import Literal, cast

import mwparserfromhell

import app.products.records as record_store
import app.storage.draft_rows as draft_rows
from app.core.errors import error_result
from app.drafts import management as draft_management
from app.drafts import service as draft_service
from app.integrations.mediawiki import find_representative_image_param, get_template_data
from app.integrations.mediawiki.revisions import get_page_snapshot
from app.products.format_contract import plain_markup
from app.products.infobox import category_for_template
from app.products.linking import infobox_fields, linked_record_problem
from app.products.projection import PARAMETER
from app.products.record import normalize_record
from app.products.revision_boxes import BoxKind, BoxProblem, classify_boxes, page_boxes
from app.products.wiki_inputs import allowed_template as _allowed_template
from app.products.wiki_inputs import required_title as _required_title
from app.publication import approvals as publication_store
from app.wikitext.patches import apply_section_patches
from app.wikitext.template_fields import filter_ai_fields
from app.wikitext.wikitext import generate_wikitext


def save_draft(
    principal,
    wiki_cookies,
    page_title: str,
    mode: Literal["new", "edit"],
    template_name: str = "",
    fields: dict[str, str] | list[dict[str, str]] | None = None,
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

    mode=new builds the page from template_name, fields, and body_wikitext. A list of fields
    writes one infobox per item, for a model page with one infobox per hardware revision.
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
        old_link = draft_rows.draft_product(parent["draft_id"], parent["owner"])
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
    # A replacement the user asked for stays a replacement through later web edits.
    edit_policy = (
        "replace" if parent and parent["refs"].get("edit_policy") == "replace" else "preserve"
    )
    if patches is not None and (mode != "edit" or full_wikitext.strip()):
        raise ValueError("patches requires mode=edit and cannot be combined with full_wikitext")
    if mode == "new":
        selected_template = template_name or (parent["template_name"] if parent else "")
        # Existing full-text document drafts can have no infobox template.
        if selected_template or not (parent and full_wikitext.strip()):
            template = _allowed_template(selected_template)
            templatedata = get_template_data(template)
            image_param = find_representative_image_param(templatedata)
        clean_fields = (
            [filter_ai_fields(box, templatedata) for box in fields]
            if isinstance(fields, list)
            else filter_ai_fields(fields or {}, templatedata)
        )
        wikitext = (
            full_wikitext
            if parent and full_wikitext.strip()
            else generate_wikitext(cast(str, template), clean_fields, body_wikitext.strip())
        )
        if parent and full_wikitext.strip():
            fields = infobox_fields(wikitext, template) if template else None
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
    if parent and (problem_code := _generated_infobox_change(parent["wikitext"], wikitext)):
        return {"saved": False, "error_code": problem_code, "outcome": "review"}
    if parent:
        wikitext = _without_stale_projection(parent["wikitext"], wikitext)
        edited = page_boxes(wikitext)
        if mode == "new" and edited.has_revisions and not edited.boxes[0].params.get(PARAMETER):
            # As for a published page: changed revision rows need validation to rebuild it,
            # whether the draft had one infobox or one per revision.
            return {
                "saved": False,
                "error_code": "revision_projection_required",
                "outcome": "review",
                "next_actions": ["validate_document"],
            }
    elif base_text and page_boxes(wikitext).has_revisions:
        # A revision page's projection is never saved stale, whichever path saves it.
        wikitext = _without_stale_projection(base_text, wikitext)
    if product_id:
        linked = record_store.get_product_record(product_id, owner)
        if not linked or linked["record_hash"] != record_hash:
            return {
                "saved": False,
                "error_code": "record_version_conflict",
                "outcome": "review",
                "next_actions": ["list_wiki_drafts"],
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
        problem = linked_record_problem(wikitext, linked["record"], record_validation)
        if problem and not problem[1]:
            return {
                "saved": False,
                "error_code": problem[0],
                "outcome": "review",
            }
        if problem:
            return {
                "saved": False,
                "outcome": "review",
                "error_code": problem[0],
                "errors": problem[1],
                "next_actions": ["write one infobox per revision, each matching the Record"],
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
        return error_result(
            exc,
            outcome="review",
            published=None,
            saved=False,
            next_actions=["list_wiki_drafts"],
        )
    except sqlite3.Error:
        return {
            "saved": False,
            "outcome": "blocked",
            "error_code": "storage_error",
            "retryable": True,
        }
    keys = ("draft_id", "page_title", "mode", "status", "content_hash", "base_revision_id")
    return {
        **{key: draft[key] for key in keys},
        "validation": draft["validation"],
        "saved": True,
        "already": draft.get("already", False),
        "product_id": product_id or None,
        "record_hash": record_hash or None,
        "source_draft_id": source_draft_id or None,
    }


def _product_boxes(code) -> list:
    return [
        (node, category)
        for node in code.filter_templates(recursive=False)
        if (category := category_for_template(str(node.name)))
    ]


def _generated(node) -> str:
    return (
        str(node.get(PARAMETER).value).strip() if node is not None and node.has(PARAMETER) else ""
    )


def _visible(node) -> dict:
    if node is None:
        return {}
    return {
        str(p.name).strip(): str(p.value).strip()
        for p in node.params
        if str(p.name).strip() != PARAMETER
    }


def _generated_infobox_change(before: str, after: str) -> str | None:
    """A web edit may change what readers see, not the generated 정규화 사양, and not in a
    way that makes MediaWiki and the server read different values. A page may hold one
    infobox per hardware revision, each with its own `버전`.
    """
    page = classify_boxes(_product_boxes(mwparserfromhell.parse(after)))
    if page.kind is BoxKind.NONE:
        return None
    if page.kind is BoxKind.INVALID:
        # More infoboxes than one product page has stay `multiple_product_infoboxes`; the
        # rules of a page with one infobox per revision name themselves.
        if {BoxProblem.UNRELATED, BoxProblem.LABEL_REQUIRED} & set(page.problems):
            return "multiple_product_infoboxes"
        return page.problems[0].value
    for box in page.boxes:
        if not all(plain_markup(param.name) for param in box.node.params):
            return "infobox_parameter_name_markup"
        names = [str(param.name).strip() for param in box.node.params]
        if len(names) != len(set(names)):
            return "duplicate_infobox_parameter"
    new = page.boxes[0].node
    old = next((node for node, _ in _product_boxes(mwparserfromhell.parse(before))), None)
    if _generated(new) and _generated(new) != _generated(old):
        return "generated_parameter_edited"
    return None


def _without_stale_projection(before: str, after: str) -> str:
    """Drop the generated 정규화 사양 when an edit changed the visible rows it was built
    from: an absent projection is honest, a stale one keeps the old facts. A page with one
    infobox per hardware revision is rebuilt by validation with a source for every row.
    """
    code = mwparserfromhell.parse(after)
    boxes = [node for node, _ in _product_boxes(code)]
    if not boxes or not boxes[0].has(PARAMETER):
        return after
    old = [node for node, _ in _product_boxes(mwparserfromhell.parse(before))]
    if [_visible(node) for node in boxes] == [_visible(node) for node in old]:
        return after
    boxes[0].remove(PARAMETER)
    return str(code)
