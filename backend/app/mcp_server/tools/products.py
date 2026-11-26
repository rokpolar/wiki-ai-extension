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
    def get_product_schema(category: str = "", include_json_schema: bool = True) -> dict:
        """Return the structured product schema (fields, units, value states, infobox params).

        The product identity fields are top-level fields in a Product Record; there is no
        nested ``identity`` object and no ``sku`` field. Record variant and hardware_revision
        explicitly at the top level for a single revision. For a model whose sources name several
        hardware revisions, leave root revision/variant null, store what every revision shares in
        fields, each revision's own facts in revisions[] (name, hardware_revision, fields), and write
        one complete infobox per revision in one model page, each with the same 이름 and 제조사 and
        its own 버전. Color and option SKUs stay in the sourced skus list and are never revisions.
        hardware_revision is optional for a single revision: use null when official sources do not
        specify one. Missing revision labels alone are not a reason to reject or hold a product.
        Never invent a revision, and never merge separately marketed models into one page.

        Categories: case, motherboard, modt (a board with a soldered laptop processor), cpu_cooler,
        fan, psu, gpu, cpu, ram, ssd, hdd, accessory, laptop, minipc, monitor, tablet_pc.
        Official specification conflicts go in source_conflicts and block publication. unknown, not_applicable,
        false, and 0 are different values. Dates keep their precision (YYYY or YYYY-MM).
        Give one category to get only that category. include_json_schema=false leaves out each
        category's record JSON Schema (the largest part), which writing a page does not need.
        """
        context._session()
        document = schema_document(category.strip() or None)
        if not include_json_schema:
            for spec in document.get("categories", {}).values():
                spec.pop("json_schema", None)
        return document
