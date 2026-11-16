"""Products tool registration."""

from __future__ import annotations

from app.mcp_server import context
from app.policy.editorial import policy_document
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
