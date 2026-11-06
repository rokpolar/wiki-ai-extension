# SFFWiki Infobox Backfill Audit

- Mode: `AUDIT_ONLY` (wiki edits and publication prohibited)
- Base branch: `main`; tracking branch: `docs/infobox-audit-2026-11`
- Product schema: `2026-10-28.1`; projection contract: `1`
- Full inventory: **345** namespace-0 pages, allpages continuation exhausted
- Product-template-bearing pages: **338**; without recognized product template: **7** (not yet classified)
- Audited: **320/345 (92.75%)**
- Next entry: manifest index **321**, `TestPSU`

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

## Batch 006 (manifest indices 201–240)

- 40 Intel CPU product pages audited at their frozen inventory MediaWiki revisions. All previously audited 200 page revisions were rechecked; none changed.
- State: `needs_correction` 40; `needs_backfill` 0; `read_error` 0; `awaiting_user` 0.
- 40 parseable normalized JSON projections; all 40 `projection_valid=true`, indicating structural/display consistency only.
- Every normalized projection lacks the current Product Record `identity.product_id` (40). No identifiers were generated.
- 37 missing images. Three pages have existing image filenames: `Intel Core i5-12400F`, `Intel Core i7-12700K`, `Intel Core i7-12700KF`; image match/reuse rights were not verified.
- Seven Core Ultra pages have a suspected memory-support parsing defect: comma-containing parentheses were split across separate normalized `items`. This is a projection repair candidate, not a confirmed manufacturer specification error.
- Server audit: {"INFOBOX_FORMAT_NORMALIZABLE":40,"INFOBOX_VALUE_NONSTANDARD":40,"MISSING_RECOMMENDED_SPEC":40,"SOURCE_LOCATOR_PLACEHOLDER":40,"IMAGE_MISSING":37,"BODY_REPEATED_SKELETON":16,"SOURCE_SHARED_ACROSS_MODELS":5}.
- Five pages have `SOURCE_SHARED_ACROSS_MODELS` warnings (a common vendor PDF is used); model applicability is unresolved. Repeated body prose detected on 16 pages.
- Manufacturer facts and source URL reachability were **not** independently verified (`facts_verified=false`). All source locator values remain generic (`본문 근거`).
- Detailed evidence: [batch-006.json](audit/batch-006.json).

## Aggregate through batch 006

- Completed: **240 of 345 (69.57%)**; remaining **105**.
- Representative states: {"needs_correction":227,"needs_backfill":8,"non_product":2,"needs_evidence":3}.
- Structurally valid normalized projections: **230** (190 prior + 40 current). Three contain a Product ID; **227** do not.
- Product pages missing normalized projections: **8**. Non-product pages: **2**.
- Suspected memory-support parser splits: **7** in batch 006. These need source/representation review.
- All scanned pages remain manufacturer-fact-unverified (`facts_verified=false`).
- Combined issue counts through batch 006: {"IMAGE_MISSING":223,"INFOBOX_FORMAT_NORMALIZABLE":164,"INFOBOX_VALUE_NONSTANDARD":222,"SOURCE_LOCATOR_PLACEHOLDER":227,"PRODUCT_ID_MISSING":227,"MISSING_RECOMMENDED_SPEC":197,"BODY_THIN":37,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":11,"NAME_MISMATCH":6,"PROJECTION_MISSING":8,"SOURCE_MISSING":7,"NORMALIZED_DATA_MISSING":8,"PRODUCT_NAME_REQUIRES_REVIEW":3,"BODY_CITATION_MISSING":38,"UNMARKED_TEST_PAGE":2,"NON_PRODUCT_TEMPLATE":1,"CATEGORY_ALIAS_DUPLICATE":1,"BODY_EMPTY":1,"MISSING_CORE_SPEC":3,"MISSING_MANUFACTURER":5,"BODY_LANGUAGE_MIX":3,"BODY_REPEATED_SKELETON":27,"NON_PRODUCT_PAGE":1,"VERSION_SCOPE_UNCLEAR":8,"REVISION_SCOPE_REVIEW":8,"PROJECTION_IDENTITY_MISMATCH":1,"TITLE_IDENTITY_ALIAS_REVIEW":1,"MEMORY_SUPPORT_SPLIT_SUSPECT":7,"SOURCE_SHARED_ACROSS_MODELS":5}.

## Batch 007 (manifest indices 241–280)

- 40 product pages inspected at the frozen MediaWiki revisions; category mix: {"cpu":16,"case":5,"monitor":1,"psu":6,"gpu":5,"motherboard":7}.
- All 240 previously audited pages were revision-rechecked: none changed. All 40 current pages match frozen revision IDs.
- Classification: `needs_correction` **36**, `needs_backfill` **4**; read errors 0; awaiting-user 0.
- 36 parseable normalized JSON projections, with `projection_valid=true`. All 36 lack `identity.product_id`, requiring verified identity backfill. Projection validity does **not** establish fact accuracy.
- Four product candidates have no normalized projection and no documented external source: `LAOPENG LP-P6`, `LAOPENG LP-P8`, `LIAN LI DAN B4-mATX`, `NVIDIA RTX PRO 5000 48GB Blackwell`. All four have title/infobox name differences to review. In particular `LAOPENG LP-P6` versus `LP-P6 V2` may indicate a separate hardware revision; no split or merge was performed.
- Images: 30 missing; 10 existing with insufficient rights/provenance documentation. No permission was inferred from existence.
- Server audit findings: {"MISSING_RECOMMENDED_SPEC":58,"INFOBOX_VALUE_NONSTANDARD":47,"SOURCE_LOCATOR_PLACEHOLDER":36,"IMAGE_MISSING":30,"INFOBOX_FORMAT_NORMALIZABLE":25,"BODY_REPEATED_SKELETON":18,"BODY_CITATION_MISSING":14,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":10,"BODY_THIN":9,"SOURCE_SHARED_ACROSS_MODELS":7,"NAME_MISMATCH":4,"PROJECTION_MISSING":4,"SOURCE_MISSING":4,"BODY_LANGUAGE_MIX":3,"MISSING_MANUFACTURER":3,"MISSING_CORE_SPEC":1}.
- Seven CPU articles reuse a common vendor support source; the per-model applicability requires independent validation. Repeated body skeletons flagged in 18 pages.
- Manufacturer specification facts, source link reachability, image model matching, revision claims, and publication rights were **not independently verified** (`facts_verified=false`).
- Detailed read-only audit: [batch-007.json](audit/batch-007.json).

## Aggregate through batch 007

- Completed: **280 of 345 (81.16%)**, pending **65**.
- Classification totals: {"needs_correction":263,"needs_backfill":12,"non_product":2,"needs_evidence":3}.
- Structurally valid normalized projections: **266** (230 prior + 36 current). Of these, **3** include Product IDs and **263** lack them.
- Product pages without normalized projection: **12** (8 prior + 4 current). Non-product pages: **2**.
- Combined issue counts through batch 007: {"IMAGE_MISSING":253,"INFOBOX_FORMAT_NORMALIZABLE":189,"INFOBOX_VALUE_NONSTANDARD":269,"SOURCE_LOCATOR_PLACEHOLDER":263,"PRODUCT_ID_MISSING":263,"MISSING_RECOMMENDED_SPEC":255,"BODY_THIN":46,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":21,"NAME_MISMATCH":10,"PROJECTION_MISSING":12,"SOURCE_MISSING":11,"NORMALIZED_DATA_MISSING":12,"PRODUCT_NAME_REQUIRES_REVIEW":7,"BODY_CITATION_MISSING":52,"UNMARKED_TEST_PAGE":2,"NON_PRODUCT_TEMPLATE":1,"CATEGORY_ALIAS_DUPLICATE":1,"BODY_EMPTY":1,"MISSING_CORE_SPEC":4,"MISSING_MANUFACTURER":8,"BODY_LANGUAGE_MIX":6,"BODY_REPEATED_SKELETON":45,"NON_PRODUCT_PAGE":1,"VERSION_SCOPE_UNCLEAR":8,"REVISION_SCOPE_REVIEW":8,"PROJECTION_IDENTITY_MISMATCH":1,"TITLE_IDENTITY_ALIAS_REVIEW":1,"MEMORY_SUPPORT_SPLIT_SUSPECT":7,"SOURCE_SHARED_ACROSS_MODELS":12}.
- All inspected pages remain manufacturer-fact-unverified; human review is required before any corrective backfill or wiki publication.

## Batch 008 (manifest indices 281–320)

- 40 namespace-0 pages examined at frozen MediaWiki revisions; **31 production product candidates** and **9 explicitly marked test pages**. All previously audited 280 revisions were rechecked: none changed.
- Classification: `needs_correction` 31, `non_product` 9 (test-only), `needs_backfill` 0, `read_error` 0, `awaiting_user` 0.
- All 31 production product pages contain parseable normalized JSON and have `projection_valid=true`. One page, `Noctua NH-L9i-17xx`, has a Product ID (`cpu_cooler:noctua:nh-l9i-17xx`); **30** are missing `identity.product_id`.
- The nine `Test*` entries are not production products: each has `<!-- sffwiki:filter-test -->` and `|문서 상태=test`. These pages are included in total audit page coverage but excluded from product corrections. They were not edited or deleted.
- Three revision-scope warnings: `SSUPD MESHROOM D`, `SilverStone ST30SF`, `SilverStone ST45SF`. Hardware revisions mentioned in body prose are not grounds for inferring an independent SKU, product ID, or a page split.
- Two `INTERNAL_NOTE_EXPOSED` heuristic warnings: `SilverStone Extreme 1000Rz Platinum` and `SilverStone Extreme 850R Platinum`. Context suggests certification/editorial explanatory text; these warnings **may be false positives** and require manual editorial review.
- A SilverStone manufacturer comparison page is shared among 13 product pages. Model-specific applicability and locator specificity require verification; a shared source alone is not a factual error.
- Server issue counts: {"MISSING_RECOMMENDED_SPEC":67,"IMAGE_MISSING":30,"SOURCE_LOCATOR_PLACEHOLDER":30,"BODY_CITATION_MISSING":29,"BODY_THIN":27,"INFOBOX_FORMAT_NORMALIZABLE":25,"BODY_REPEATED_SKELETON":16,"SOURCE_SHARED_ACROSS_MODELS":13,"TEST_PAGE":9,"INFOBOX_VALUE_NONSTANDARD":7,"VERSION_SCOPE_UNCLEAR":3,"INTERNAL_NOTE_EXPOSED":2}.
- Image evidence: 30 missing on production products; `Phanteks T30-120` has an existing image but model-match/rights review was not completed.
- No manufacturer fact check, external link reachability check, image permission determination, or backfill performed (`facts_verified=false`).
- Detailed evidence: [batch-008.json](audit/batch-008.json).

## Aggregate through batch 008

- Completed **320 of 345 (92.75%)**; **25** pending.
- Classified counts: {"needs_correction":294,"needs_backfill":12,"non_product":11,"needs_evidence":3}.
- Structurally valid normalized projections: **297** (266 previous + 31 current), of which **4** include Product IDs and **293** lack them.
- Production product pages without normalized projection: **12**. Non-product pages (including test pages): **11**.
- Combined issue counts: {"IMAGE_MISSING":283,"INFOBOX_FORMAT_NORMALIZABLE":214,"INFOBOX_VALUE_NONSTANDARD":276,"SOURCE_LOCATOR_PLACEHOLDER":293,"PRODUCT_ID_MISSING":293,"MISSING_RECOMMENDED_SPEC":322,"BODY_THIN":73,"IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT":21,"NAME_MISMATCH":10,"PROJECTION_MISSING":12,"SOURCE_MISSING":11,"NORMALIZED_DATA_MISSING":12,"PRODUCT_NAME_REQUIRES_REVIEW":7,"BODY_CITATION_MISSING":81,"UNMARKED_TEST_PAGE":2,"NON_PRODUCT_TEMPLATE":1,"CATEGORY_ALIAS_DUPLICATE":1,"BODY_EMPTY":1,"MISSING_CORE_SPEC":4,"MISSING_MANUFACTURER":8,"BODY_LANGUAGE_MIX":6,"BODY_REPEATED_SKELETON":61,"NON_PRODUCT_PAGE":1,"VERSION_SCOPE_UNCLEAR":11,"REVISION_SCOPE_REVIEW":11,"PROJECTION_IDENTITY_MISMATCH":1,"TITLE_IDENTITY_ALIAS_REVIEW":1,"MEMORY_SUPPORT_SPLIT_SUSPECT":7,"SOURCE_SHARED_ACROSS_MODELS":25,"INTERNAL_NOTE_EXPOSED":2,"TEST_PAGE":9,"NON_PRODUCT_TEST_PAGE":9}.
- All observed product facts remain externally unverified; structural validation is not a substitute for manufacturer-source verification.

## Subsequent batches

Resume from `manifest.json` index **321** (`TestPSU`). Process the remaining 25 pending documents at most 40 per run. Confirm explicit test-page markers for test items, recheck prior revisions and keep `AUDIT_ONLY` (no SFFWiki edits, publishing, image uploads, or backfill).
