# Memory families and SKU specifications

Store memory-family values as numeric arrays and display them in the infobox with `/` separators. Existing single-value objects in `fields.capacity` and `fields.speed` remain accepted.

```json
{
  "fields": {
    "capacity_gb": {"items": [16, 32], "source_ids": ["s1"]},
    "speed_mts": {"items": [4800, 5600, 6000], "source_ids": ["s1"]}
  },
  "skus": [
    {"sku": "MODEL-16-6000", "capacity_gb": 16, "speed_mts": [4800, 6000], "timings": "CL30", "source_ids": ["s1"]},
    {"sku": "MODEL-32-5600", "capacity_gb": 32, "speed_mts": [4800, 5600], "timings": "CL36", "source_ids": ["s1"]}
  ]
}
```

These are synthetic format examples. Major facts still require sources; validate each SKU's variant, color, option, hardware revision and source applicability. Capacity is the whole kit in GB, and transfer rate is MT/s. Do not infer a MHz-to-MT/s conversion. If timings differ by speed, do not put independent lists into one SKU's `timings`. Record only the `speed_mts` and timing combinations verified for that SKU.

Normalization displays `용량=16 / 32 GB` and `동작 클럭=4800 / 5600 / 6000 MT/s`, and emits a flat JSON array in `SKU 사양`. Preserve the Record's original source IDs. Saving or publishing stops with `memory_sku_mismatch` when SKU metadata differs from or is missing from the Record. Do not invent capacity × speed combinations from infobox summaries.

The active filter source is maintained in the `filter/` folder of the separate private [sffwiki](https://github.com/rokpolar/sffwiki) site repository. Its public path remains `/filter-extension/?g=DRAM`. Numeric selection matches actual array values, and multiple specifications must match together in one SKU. Existing URLs containing range filters remain supported, but evaluate actual array values. For SKUs 16 GB/6000 and 32 GB/5600, a query for 32 GB/6000 must not match.

A legacy page without SKU data can match a combination of single values or one multi-value constraint. If several constraints are selected and the page has multiple values without SKU combinations, exclude it. Do not overwrite the original text or infer combinations from list positions. Interpret `32GB (16GB×2)` as a 32 GB total only when the arithmetic agrees. Invalid JSON and units are not evidence for a combination.

Checks:

```sh
python -m pytest -q backend/tests/products/test_memory_specs.py

# Run the following in the filter folder of a sffwiki checkout.
cd ../sffwiki/filter
python -m pytest -q backend/tests
cd frontend
npm ci
npm run check
npm test
npm run build
```

The separate filter repository tracks the build output in `backend/static`. Its current cache prefix is `filter:v4`; it keeps older index formats separate. No DB schema change or bulk conversion of product data is required. Wiki template and home-page sources are in `infra/sffwiki/pages/` of the private sffwiki repo; before an authorized application, compare the latest revision and back up its text. Private drafts, approvals and publication records remain preserved.
