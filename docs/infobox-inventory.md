# Product infobox inventory (read-only)

Current verified snapshot (2026-11-09 KST): [post-deletion reconciliation](audits/infobox-backfill/remediation/post-deletion-reconciliation-2026-11-09.md), [latest JSON](audits/infobox-backfill/inventory/latest-inventory.json). All 328 template pages were read: 312 products with valid projections and 16 test pages without projections; product projection gaps are zero. Earlier snapshots remain historical evidence. This is structural coverage, not a manufacturer-fact, SKU or image-quality certification.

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
valid, has at least one asserted root field, every asserted root field has
**only source IDs that exist in the projection's `sources` list**, the
explicit document status is `production`, and the title is not flagged
as obviously test-like. Test-like titles are still **included in the inventory**
but never suggested as agent-ready without review.

The output uses `asserted_field_count` and `source_linked_field_count`;
the older `verified_field_count` name was removed because a matching source
ID does **not** verify the underlying claim. Source URLs, quoted specifications,
revision scope, conditional configurations, individual SKU applicability, and
image permissions require separate review. Nothing here is publication approval.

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

## 2026-11-07 operational read-only audit

The existing SFFWiki `audit_wiki_pages` tool scanned **345/345** pages in seven
batches of at most 50: 322 product pages, 16 marked test pages, and 7 general
pages. It reported **14 `PROJECTION_MISSING`** findings. A targeted recheck
confirmed that the 14 Wiki revisions match the existing review queue and two
have saved Records (FormD T1 V2.1 and ZOTAC RTX 4080 SUPER).

See [operational recheck and review gates](audits/infobox-backfill/remediation/infobox-live-readonly-recheck-2026-11-07.md).

**Do not equate this older audit tool's 345-page population with this CLI's
`embeddedin` enumeration.** The CLI must be run separately to obtain its
`valid_projection`, `legacy_without_projection`, and stale/invalid counts.
Both scans are read-only. Neither scan authorizes wiki edits.
