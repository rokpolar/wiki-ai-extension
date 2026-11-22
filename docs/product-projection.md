# Public product comparison contract

The producer preserves the visible infobox specifications and adds nowiki JSON v1 in `정규화 사양`. The neutral contract is `shared/product_projection.json`. This repository checks it against the application copy with `python scripts/check-product-projection.py`; the independently deployed filter, in the `filter/` folder of the [site repository](https://github.com/rokpolar/sffwiki), bundles its own copy and pinned synthetic examples. See [shared contract evidence](../shared/README.md) for cross-repository checks and updates.

The JSON contains `category`, `document_status`, `fields`, `configurations`, `display_fields` and `display_hash`. A page with one infobox per hardware revision (see [infoboxes.md](infoboxes.md#hardware-revisions)) keeps the JSON in its first infobox only: the top level still describes that infobox, `fields` and `configurations` hold what every revision shares, `revisions[]` each revision's own, and the optional `infoboxes` list binds every infobox (`hardware_revision`, `display_fields`, `display_hash`) in page order. The contract `version` is unchanged; a consumer that ignores `infoboxes` reads the first infobox as before. Validation reuses the stored JSON whole only while every infobox still shows what its entry hashed; any other edit rebuilds it from the rows and their sources. Dimensions retain named axes and units; quantities retain values and units; prices retain amount, currency, price type, region and reference date. Keep conditional specifications in the same configuration. Escape `<`, `>` and `|` inside JSON so that a value containing a nowiki closing sequence cannot escape the template. If visible fields change or are added, reject structured JSON whose display hash no longer matches.

The filter's `format_version` is 3 and its Redis prefix is `filter:v4`. When a page has no valid JSON, parse only explicit single values with matching units and dimensions with named axes. Do not take the first number or maximum from values such as `3.7슬롯`, `RTX 4060`, `GPU332/336mm` or mixed configuration conditions and use it as a length. Keep the original text in cards, search and comparison views. Separate common and conditional values. Multiple constraints must match within the same configuration or SKU; do not sort conditional axes by a common maximum.

Do not convert prices between currencies. Create separate axes for each currency and price type. Amounts with an unknown currency stay in raw text and money metadata, without a numeric axis. Select KRW as the default currency when present; otherwise use the most common currency, with currency-code order as the tie-breaker. Normalize memory-generation and manufacturer tags for comparison without overwriting detailed raw text. Keep MHz and MT/s distinct.

Public product pages use namespace 0; absence of an explicit status means production. A Record supports `document_status=production|test`, and writes the same status into `문서 상태` and the JSON. Search, publication and filtering share the policy for explicit test/시험/테스트/sandbox statuses, test markers and non-product namespaces. A real product is not excluded merely because its name contains “Test”.

## Operational transition and existing-page review

A code change does not edit Wiki pages. The following operations need their own authorization.

1. Add the string parameters `정규화 사양` and `문서 상태` to each product template's TemplateData. `templatedata_proposal(category)` returns a proposal. The JSON does not need visible rendering; the included HDD template accepts both arguments without displaying them.
2. Review ambiguous dimensions and test statuses in existing CPU, GPU and case pages. The candidates below are review examples. This change did not infer their values or move their pages.
3. Rebuild the Record from verified sources and review the new infobox. Keep values that cannot be converted as unresolved raw text. Preserve the original revision ID, text and proposal so the prior revision remains available for rollback.
4. Deploy the producer and filter, then run the authenticated internal refresh. The new cache prefix separates the snapshots. API errors and partial batch failures must not replace the last successful snapshot. A last-good snapshot within 24 hours carries stale metadata after refresh failure.
5. Check case configuration combinations, GPU slot/thickness fields, USD/KRW, real DDR5 products, explicit test-page exclusion, comparison-column widths and long raw text. On failure, restore the previous code and preserved Wiki revision without deleting the existing cache.

| Review candidate | Reason not to convert automatically | Evidence needed |
|---|---|---|
| SSUPD Meshlicious CPU/GPU | Three-slot and four-slot configurations differ | Cooler height and GPU length/thickness for the same configuration |
| DAN C4-SFX GPU | 3.7 slots cannot be converted to mm | Actual length, height, thickness and slot width |
| LAOPENG LP-P6 GPU | Model number 4060 is not a length | Manufacturer dimensions and compatible configuration |
| CPU test/TestCPU/Testcpu2 candidates | A title does not establish test intent | Authoring intent, explicit status and appropriate namespace |

Keep the refresh token only on the server and internal scheduler. An empty token denies refresh requests. Production build/readiness fails when Redis is unavailable; memory fallback requires explicit mock mode. `/livez` checks liveness; `/readyz` and `/api/health` check readiness.
