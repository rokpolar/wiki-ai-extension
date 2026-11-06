# SFFWiki Infobox Backfill Audit

- Mode: `AUDIT_ONLY` (wiki edits and publication prohibited)
- Base branch: `main`; tracking branch: `docs/infobox-audit-2026-11`
- Product schema: `2026-10-28.1`; projection contract: `1`
- Full inventory: **345** namespace-0 pages, allpages continuation exhausted
- Product-template-bearing pages: **338**; without recognized product template: **7** (not yet classified)
- Audited: **160/345 (46.38%)**
- Next entry: manifest index **161**, `Cooler Master V SFX Gold 750 ATX 3.1`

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

## Batch 004 (manifest indices 121–160)

- 40 distinct pages audited; category mix: {"cpu":2,"case":1,"motherboard":18,"psu":16,"non_product":1,"gpu":2}. Prior 120 revisions checked: none changed.
- Representative states: {"needs_correction":33,"needs_backfill":3,"non_product":1,"needs_evidence":3}; read errors 0.
- 36 product pages have normalized JSON and `projection_valid=true`. Of those, 33 lack `identity.product_id`; three CORSAIR SF Platinum ATX 3.1 pages have it, but need body citation evidence.
- Three product pages without normalized JSON and without sources: `ARSYLID M24 pro` (case), `Colorful RTX5070 mini` (GPU), `Colorful iGame RTX5050 Ultra OC 8GB` (GPU). Their infobox/title name differences are identity review candidates, **not verified model conflicts**.
- `AutoDocs 연결 테스트` uses the `인물정보` template, not a product infobox, and is classified `non_product`.
- Image rights evidence insufficient for five pages: `ARSYLID M24 pro`, `ASUS ROG STRIX X870-I GAMING WIFI`, `ASUS ROG STRIX Z890-I GAMING WIFI`, `Colorful iGame B850I MINI OC V14`, `Colorful iGame RTX5050 Ultra OC 8GB`. No image permission was inferred or granted.
- Server audit issue counts: {"MISSING_RECOMMENDED_SPEC":55,"IMAGE_MISSING":34,"SOURCE_LOCATOR_PLACEHOLDER":33,"INFOBOX_VALUE_NONSTANDARD":19,"INFOBOX_FORMAT_NORMALIZABLE":18,"BODY_CITATION_MISSING":16,"BODY_THIN":14,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":5,"NAME_MISMATCH":3,"PROJECTION_MISSING":3,"SOURCE_MISSING":3,"MISSING_CORE_SPEC":3,"BODY_LANGUAGE_MIX":2,"UNMARKED_TEST_PAGE":1,"CATEGORY_ALIAS_DUPLICATE":1,"BODY_EMPTY":1,"MISSING_MANUFACTURER":1}.
- Source links and manufacturer specification facts were **not** independently reverified (`facts_verified=false`); `projection_valid` means only structural/display consistency.
- [Detailed batch 004 report](audit/batch-004.json)

## Aggregate through batch 004

- Completed: **160 of 345 (46.38%)**; remaining: **185**
- State totals: {"needs_correction":153,"needs_backfill":3,"non_product":1,"needs_evidence":3}
- Product pages with structurally valid normalized projection: **156**; among them **153** still lack `product_id`
- Additional normalized-JSON-absent product pages: **3**; non-product pages: **1**
- Verified against original manufacturer facts: **0**; source URL reachability checks not completed
- Aggregate issue counts: {"IMAGE_MISSING":153,"INFOBOX_FORMAT_NORMALIZABLE":97,"INFOBOX_VALUE_NONSTANDARD":139,"SOURCE_LOCATOR_PLACEHOLDER":153,"PRODUCT_ID_MISSING":153,"MISSING_RECOMMENDED_SPEC":119,"BODY_THIN":14,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":5,"NAME_MISMATCH":3,"PROJECTION_MISSING":3,"SOURCE_MISSING":3,"NORMALIZED_DATA_MISSING":3,"PRODUCT_NAME_REQUIRES_REVIEW":3,"BODY_CITATION_MISSING":16,"UNMARKED_TEST_PAGE":1,"NON_PRODUCT_TEMPLATE":1,"CATEGORY_ALIAS_DUPLICATE":1,"BODY_EMPTY":1,"MISSING_CORE_SPEC":3,"MISSING_MANUFACTURER":1,"BODY_LANGUAGE_MIX":2}

## Subsequent batches

Resume from `manifest.json` index **161** (`Cooler Master V SFX Gold 750 ATX 3.1`); audit at most 40 pending pages per run. Recheck prior audited revisions and queue modified pages; do not claim completion until all 345 entries have been classified.
