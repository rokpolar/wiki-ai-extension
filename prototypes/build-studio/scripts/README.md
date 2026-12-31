# build-studio scripts

Run every command from `prototypes/build-studio/`.

| Folder | What it holds |
| --- | --- |
| `ops/` | Release and maintenance tools: sync, publish, verify, optimize, precompress, render previews, inspect, datum normalize/derive, and OpenAPI contract check |
| `builders/` | One script per hardware or case asset that writes GLBs into `public/models/` (`.mjs` runs in Node, `.py` runs in Blender) |
| `checks/` | Checks for generated assets, and `verify-studio-render.mjs` for headless Chrome render checks |
| `lib/` | Shared helpers imported by builders and ops (datum, geometry, GPU rotor, case details, rear panel) |
| `manifests/` | Generated JSON manifests (`datum-manifest.json`, `new-*-manifest.json`) |
| `assets/` | Source Blender files (`Terra.blend`) |
| `photoreal/` | Cross-platform headless Blender Cycles photorealistic studio renderer, hardware profiler, warm worker queue, and GLB lean optimizer |

Key commands:

```sh
npm run sync:models            # dry-run audit + local checks (scripts/ops/sync-models.mjs)
npm run publish:models         # full publish; models are served from the site
npm run publish:models -- --release v13   # serve models from a new R2 release instead (R2_RELEASE does the same)
npm run verify:models:live     # live end-to-end check only
node scripts/ops/normalize-datum.mjs --audit
node scripts/ops/derive-datum-manifest.mjs
node scripts/ops/verify-models.mjs SOURCE_DIR DEST_DIR
node scripts/ops/check-api-contracts.mjs
node scripts/checks/verify-studio-render.mjs --case formd-t1   # screenshot + render health
blender -b -P scripts/builders/build-atmos.py -- /path/to/Atmos
```
