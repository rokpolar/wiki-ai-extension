# SFFWiki Infobox Backfill Audit

- Mode: `AUDIT_ONLY` (wiki edits and publication prohibited)
- Base branch: `main`; tracking branch: `docs/infobox-audit-2026-11`
- Product schema: `2026-10-28.1`; projection contract: `1`
- Full inventory: **345** namespace-0 pages, allpages continuation exhausted
- Product-template-bearing pages: **338**; without recognized product template: **7** (not yet classified)
- Audited: **200/345 (57.97%)**
- Next entry: manifest index **201**, `Intel Core Ultra 5 245KF`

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

## Batch 005 (manifest indices 161–200)

- 40 documents audited with MediaWiki revision matching the frozen inventory; 160 prior audited revisions rechecked, no changes.
- Category mix: {"psu":21,"non_product":1,"case":6,"motherboard":7,"cpu":5}.
- States: {"needs_correction":34,"non_product":1,"needs_backfill":5}; read errors 0; awaiting user 0.
- 34 product pages have parseable normalized JSON and `projection_valid=true`, but lack the current Record `identity.product_id`. Do not fabricate missing identifiers.
- Five product pages have no normalized projection and require backfill assessment: `DAN C4-SFX`, `FormD T1 V2.1`, `Fractal North`, `Fractal Ridge`, `G.Skill Z5i Mini-ITX`.
- `CsrfTestPage10` has no product infobox and was classified `non_product`.
- `VERSION_SCOPE_UNCLEAR` was reported on eight pages: `DAN C4-SFX`, `FormD T1 V2.1`, `GIGABYTE B650I AORUS ULTRA`, `GIGABYTE B760I AORUS PRO`, `GIGABYTE B850I AORUS PRO`, `GIGABYTE B860I AORUS PRO ICE`, `GIGABYTE X870I AORUS PRO ICE`, `GIGABYTE Z790I AORUS ULTRA`. No revision reorganization decision was made.
- `Fractal Terra` has five configuration-scoped CPU/GPU constraints; do not combine maxima across configurations. The 'Fractal' vs 'Fractal Design' naming difference is not proof of a model conflict.
- Six existing images lack adequate usage-rights evidence: `DAN C4-SFX`, `FormD T1 V2.1`, `Fractal North`, `Fractal Ridge`, `Fractal Terra`, `G.Skill Z5i Mini-ITX`.
- Server audit findings: {"INFOBOX_VALUE_NONSTANDARD":43,"MISSING_RECOMMENDED_SPEC":38,"SOURCE_LOCATOR_PLACEHOLDER":34,"IMAGE_MISSING":33,"INFOBOX_FORMAT_NORMALIZABLE":27,"BODY_THIN":23,"BODY_CITATION_MISSING":22,"BODY_REPEATED_SKELETON":11,"VERSION_SCOPE_UNCLEAR":8,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":6,"PROJECTION_MISSING":5,"MISSING_MANUFACTURER":4,"SOURCE_MISSING":4,"NAME_MISMATCH":3,"UNMARKED_TEST_PAGE":1,"PROJECTION_IDENTITY_MISMATCH":1,"BODY_LANGUAGE_MIX":1}.
- Manufacturer specifications, source applicability, and source URL reachability remain unverified; structural projection consistency is separate from factual accuracy.
- Detailed results: [batch-005.json](audit/batch-005.json).

## Aggregate through batch 005

- Completed: **200 of 345 (57.97%)**; remaining: **145**
- Representative states: {"needs_correction":187,"needs_backfill":8,"non_product":2,"needs_evidence":3}
- Structurally valid normalized projections: **190** (156 previous + 34 current). Three of those 190 have a Product ID; 187 do not.
- Product pages missing normalized projections: **8**. Non-product pages: **2**.
- Unresolved manufacturer fact checks: all scanned documents (`facts_verified=false`).
- Combined issue counts: {"IMAGE_MISSING":186,"INFOBOX_FORMAT_NORMALIZABLE":124,"INFOBOX_VALUE_NONSTANDARD":182,"SOURCE_LOCATOR_PLACEHOLDER":187,"PRODUCT_ID_MISSING":187,"MISSING_RECOMMENDED_SPEC":157,"BODY_THIN":37,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":11,"NAME_MISMATCH":6,"PROJECTION_MISSING":8,"SOURCE_MISSING":7,"NORMALIZED_DATA_MISSING":8,"PRODUCT_NAME_REQUIRES_REVIEW":3,"BODY_CITATION_MISSING":38,"UNMARKED_TEST_PAGE":2,"NON_PRODUCT_TEMPLATE":1,"CATEGORY_ALIAS_DUPLICATE":1,"BODY_EMPTY":1,"MISSING_CORE_SPEC":3,"MISSING_MANUFACTURER":5,"BODY_LANGUAGE_MIX":3,"BODY_REPEATED_SKELETON":11,"NON_PRODUCT_PAGE":1,"VERSION_SCOPE_UNCLEAR":8,"REVISION_SCOPE_REVIEW":8,"PROJECTION_IDENTITY_MISMATCH":1,"TITLE_IDENTITY_ALIAS_REVIEW":1}

## Subsequent batches

Resume from `manifest.json` index **201** (`Intel Core Ultra 5 245KF`); audit at most 40 pending pages per run. Recheck prior audited revisions and queue modified pages; do not claim completion until all 345 entries have been classified.
