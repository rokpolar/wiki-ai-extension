"""Products tool registration."""

from __future__ import annotations

import sqlite3

from app.drafts import status as workflow
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import get_page_snapshot
from app.mcp_server import context
from app.policy.editorial import policy_document
from app.products.migration import dry_run
from app.products.record import normalize_record
from app.products.schema import schema_document


def register_tools(mcp):
    @mcp.tool(title="SFFWiki editorial policy", annotations=context.READ_ONLY)
    def get_editorial_policy() -> dict:
        """Return the single versioned writing policy that drafts are validated against.

        Use prepare_document and validate_document for article writing.
        This separate read recovers the current policy without storing a document.
        """
        context._session()
        return policy_document()

    @mcp.tool(title="SFFWiki product schema", annotations=context.READ_ONLY)
    def get_product_schema(category: str = "") -> dict:
        """Return the structured product schema (fields, units, value states, infobox params).

        The product identity fields are top-level fields in a Product Record; there is no
        nested ``identity`` object and no ``sku`` field. Record variant and hardware_revision
        explicitly at the top level for a single version. For a model with multiple versions,
        leave root revision/variant null, store scoped facts in revisions, and write version sections
        within one model page. Option-specific SKUs belong in the sourced skus list and draft option table.
        hardware_revision is optional: use null when official sources do not specify a revision.
        Missing revision labels alone are not a reason to reject or hold a product.

        Categories: case, motherboard, cpu_cooler, fan, psu, gpu, cpu, ram, ssd, accessory.
        Official specification conflicts go in source_conflicts and block publication. unknown, not_applicable,
        false, and 0 are different values. Dates keep their precision (YYYY or YYYY-MM).
        """
        context._session()
        return schema_document(category.strip() or None)

    @mcp.tool(title="Normalize a product record", annotations=context.READ_ONLY)
    def normalize_product_record(record: dict) -> dict:
        """Validate a structured product record and render its infobox fields deterministically.

        Use top-level keys product_id, category, manufacturer, model, variant,
        hardware_revision, model_number, aliases, fields, configurations, and sources.
        Do not wrap identity fields in an ``identity`` object; ``sku`` is not a supported field.

        Reports errors (missing sources, revision conflicts, bad values), unsupported_fields,
        unmapped_facts (no infobox param), missing_fields, and normalization_changes.
        Nothing is saved.
        """
        context._session()
        return normalize_record(record)

    @mcp.tool(title="Single-product draft status", annotations=context.READ_ONLY)
    def get_product_draft_status(product_id: str = "", wiki_title: str = "") -> dict:
        """Read frozen Record links, publication receipts and private draft states without writes.

        Use prepare_document for new or changed articles; review saved drafts through get_wiki_draft.
        Stored publication receipts do not establish that the current wiki text is unchanged.
        """
        session = context._session()
        principal = context._draft_principal(session)
        try:
            return workflow.status(
                session.username, product_id.strip(), wiki_title.strip(), principal=principal
            )
        except WikiApiError:
            return {"outcome": "blocked", "error_code": "wiki_unavailable", "retryable": True}
        except sqlite3.Error:
            return {"outcome": "blocked", "error_code": "storage_error", "retryable": True}

    @mcp.tool(title="Dry-run infobox migration", annotations=context.READ_ONLY)
    def dry_run_infobox_migration(page_title: str) -> dict:
        """Classify each infobox field of an existing page against the schema. Writes nothing.

        Statuses: parsed, composite, not_filename, unknown_param, text, empty.
        """
        session = context._session()
        snapshot = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        if not snapshot.exists:
            raise ValueError(f"문서 '{page_title}'가 없습니다.")
        return dry_run(snapshot.page_title, snapshot.wikitext, snapshot.revision_id)
