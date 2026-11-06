# SFFWiki Infobox Backfill Audit

- Mode: `AUDIT_ONLY` (wiki edits and publication prohibited)
- Base branch: `main`; tracking branch: `docs/infobox-audit-2026-11`
- Product schema: `2026-10-28.1`; projection contract: `1`
- Full inventory: **345** namespace-0 pages, allpages continuation exhausted
- Product-template-bearing pages: **338**; without recognized product template: **7** (not yet classified)
- Audited: **120/345 (34.78%)**
- Next entry: manifest index **121**, `AMD Ryzen AI 7 450G`

## Batch 001 (manifest indices 1–40)

- 40 CPU product pages reviewed at their recorded MediaWiki revisions
- State: `needs_correction` 40, `needs_backfill` 0, `read_error` 0
- All 40 pages have parseable normalized JSON and `projection_valid=true`; structural display consistency is **not** manufacturer fact verification
- All 40 normalized projection identities omit `product_id`, required by the current structured Product Record identity contract; an identity enrichment/backfill plan is needed, without guessing identifiers
- Source URLs were captured; independent evidence verification and link reachability were not completed
- Source-level server audit flags should be treated as findings, not as confirmed factual errors
- Server audit findings: {"IMAGE_MISSING":40,"INFOBOX_VALUE_NONSTANDARD":40,"SOURCE_LOCATOR_PLACEHOLDER":40,"INFOBOX_FORMAT_NORMALIZABLE":26,"MISSING_RECOMMENDED_SPEC":21}
- Detailed document-by-document evidence: [batch-001.json](audit/batch-001.json)

## Detailed finding counts (including client checks)

- `IMAGE_MISSING`: 40
- `INFOBOX_VALUE_NONSTANDARD`: 40
- `SOURCE_LOCATOR_PLACEHOLDER`: 40
- `PRODUCT_ID_MISSING`: 40
- `INFOBOX_FORMAT_NORMALIZABLE`: 26
- `MISSING_RECOMMENDED_SPEC`: 21


## Batch 002 (manifest indices 41–80)

- 40 AMD Ryzen 5/7 CPU product pages reviewed at the latest MediaWiki revision
- State: `needs_correction` 40, `needs_backfill` 0, `read_error` 0, `awaiting_user` 0
- 40 normalized JSON documents parsed successfully; all 40 have `projection_valid=true` for structural display consistency
- All 40 normalized identities lack `product_id` (current Product Record identity contract requires it). This needs structured identification repair, not an assumption of incorrect displayed specs
- Schema type/unit/enum/source-reference issues: no additional deterministic errors detected in this batch
- 40 images missing, 40 nonstandard display values, 40 imprecise source locators, 27 recommended-spec flags, 19 formatting-normalizable findings
- Official source content and source URL reachability were **not** independently reverified; `facts_verified=false` for all 40
- Previous batch (1–40) checked for revision changes before this run: none
- Detailed results: [batch-002.json](audit/batch-002.json)

## Batch 003 (manifest indices 81–120)

- 40 AMD Ryzen 7/9/Ryzen AI CPU product pages checked, all at inventory-matching MediaWiki revisions.
- States: `needs_correction` 40, `needs_backfill` 0, `read_error` 0, `awaiting_user` 0.
- All 40 have parseable normalized JSON and `projection_valid=true`; no independent manufacturer fact verification was done.
- All 40 lack `identity.product_id` in the normalized projection; do not infer an identifier without verified model identity.
- Server audit issues: {"INFOBOX_VALUE_NONSTANDARD":40,"SOURCE_LOCATOR_PLACEHOLDER":40,"IMAGE_MISSING":39,"INFOBOX_FORMAT_NORMALIZABLE":34,"MISSING_RECOMMENDED_SPEC":16}.
- One page has a photo without the `IMAGE_MISSING` finding: AMD Ryzen 7 7800X3D. Presence does not prove image reuse rights.
- Potential audit false positive: `INFOBOX_VALUE_NONSTANDARD` triggers on standard memory-speed hyphens like `DDR4-3200` and `DDR5-5600`. The shared `format_contract.canonical_param` rejects any hyphen in a list, so review the checker before treating these as incorrect product facts.
- Source URL reachability and source applicability were not independently verified.
- Prior 80 audited revisions checked this run: no changes.
- Detailed results: [batch-003.json](audit/batch-003.json).

## Aggregate through batch 003

- Completed: 120 of 345 (34.78%); remaining: 225
- Status: `needs_correction` 120; other statuses 0
- Projection valid: 120; normalized JSON present: 120; product_id absent: 120
- Combined findings by code: {"IMAGE_MISSING":119,"INFOBOX_FORMAT_NORMALIZABLE":79,"INFOBOX_VALUE_NONSTANDARD":120,"SOURCE_LOCATOR_PLACEHOLDER":120,"PRODUCT_ID_MISSING":120,"MISSING_RECOMMENDED_SPEC":64}

## Subsequent batches

Resume from `manifest.json` index **121** (`AMD Ryzen AI 7 450G`); audit at most 40 pending pages per run. Recheck prior audited revisions and queue modified pages; do not claim completion until all 345 entries have been classified.
