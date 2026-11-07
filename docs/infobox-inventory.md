# Product infobox inventory (read-only)

This document describes the first step of the infobox normalization backfill.
It creates an audit report; it does **not** update any MediaWiki pages,
records, templates, or database tables.

## Coverage

All namespace-0 pages transcluding a template declared in
`app.products.schema.CATEGORIES` are enumerated with MediaWiki's
`list=embeddedin` continuation. No page title keyword or fixed list
is used. Pages using multiple product templates are flagged for review.

Each page is read with `prop=revisions` and analyzed against the
current schema and current wiki revision. The report includes:

- template and category
- page ID and revision ID
- `projection_valid`, checked using the same `wiki_record.read`
  logic as the product MCP interface
- normalized-record presence, status, field counts, source ID counts
- number of fields with source IDs that occur in the embedded source list
- ambiguous/unresolved field names and format-only opportunities
- review flag for obvious test-like titles (not an exclusion)

`agent_ready_candidate` means only that the normalized projection is
valid, nonempty, and each exported root field has a listed source ID.
It **does not** independently verify accuracy of external claims,
conditional configurations, individual SKU applicability, or permissions.

## Execute

```sh
cd backend
python -m app.cli.infobox_inventory --output infobox-inventory.json
python -m app.cli.infobox_inventory --max-pages 10 --output /tmp/sample.json
python -m pytest -q tests/test_infobox_inventory.py
```

All requests use the public MediaWiki read API at
`https://sffwiki.org/api.php`. Override it with `--api-url` for
isolated testing. A failed API request fails the command rather than
silently reporting incomplete coverage. HTTP calls are bounded by a
20-second timeout; the script does not authenticate or post writes.

## Status classification

| Status | Meaning |
|---|---|
| `valid_projection` | `정규화 사양` v1 matches the visible infobox and current schema |
| `legacy_without_projection` | No embedded normalized record; fields may need source verification |
| `stale_or_invalid_projection` | Embedded data exists but is not accepted by the reader |
| `multiple_product_templates` | Ambiguous category/identity; needs human review |
| `missing_page_or_revision` | The page disappeared or has no visible revision |
| `missing_wikitext` | The API did not return a wikitext slot |
| `audit_error` | The reader could not process the snapshot |

This is a **snapshot**, not an authoritative dataset. Recheck each
revision immediately before proposing or applying a migration.
The report contains no approval, write key, or publication intent.

## Backfill sequence (not part of this command)

1. Audit all current namespace-0 product pages.
2. Exclude explicitly marked test pages and review ambiguous identities.
3. Compare legacy values with official or other reliable sources; attach
   source IDs and model/SKU/configuration scope.
4. Produce a separate per-page diff with current revision lock.
5. Validate the resulting Record, dimensions axes, currency/date
   semantics, and conditional facts.
6. Only after explicit approval, publish selected changed pages through
   the existing validated write pipeline and verify new revisions.
7. Re-run this inventory and verify that normalized coverage increases
   without overwriting later manual edits.

Do not automatically infer source attribution from the old infobox
strings. Do not treat `0`, `false`, `unknown`, and
`not_applicable` as the same value. Do not combine measurements from
different revisions, colors, or physical configurations.

The preexisting `infobox_format` tool targets visible display-only
changes. This audit is intentionally separate: formatting alone cannot
make a legacy entry trustworthy for agent queries.
