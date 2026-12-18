# SFFWiki Build Studio

Interactive 3D SFF PC build configurator, multi-case comparison viewer, embeddable wiki turntable, and community 3D GLB model intake pipeline.

## Architecture

### Frontend (`src/`)
- **`src/engine/`** — Three.js PBR 3D engine organized by domain:
  - Top-level facades: `StudioEngine.ts` (full configurator), `EmbedEngine.ts` (lightweight wiki embed turntable)
  - `core/` — Shared `ViewportRuntime`, `sceneSetup`, `RenderLoopController`, `PointerInteractionController`, GPU profile, mesh batching, disposal
  - `domain/` — Polymorphic `CaseProfile` hierarchy (`caseProfiles.ts`), `caseRegistry`, `hardwareCatalog`, `presets`, `multiCaseCompare`, `glbValidator`, datum specs, types
  - `assembly/` — Case loader, 6-DoF mating & variable mounting, hardware mounter, socket overlay/manager, 3D cable router, AIO tubes, procedural hardware
  - `rendering/` — Case materials/paint, PBR textures, studio environment/rooms/lighting, interior RGB lighting, GPU pathtracer & tiled SSAA snapshots
  - `simulation/` — Airflow analysis/particles, concentric fan rotor animation, RGB zones, power button, exploded view animation
- **`src/state/studioStore.tsx`** — Unidirectional React Context + pure `studioReducer` (`StudioProvider`, `useStudioState`, `useStudioDispatch`, `useStudioActions`)
- **`src/hooks/`** — Engine boot, build persistence, case switch, multi-case comparison, sandbox preview, socket picker, toast
- **`src/components/`** — Studio shell (`studio/`), model validator/submission modal (`sandbox/`), embed viewer (`embed/`), and focused controls
- **`src/api/`** — Domain HTTP clients (`client.ts`, `catalogApi.ts`, `buildsApi.ts`, `submissionsApi.ts`) re-exported via `studioApi.ts`
- **`src/styles/`** — Ordered CSS cascade partials imported by `src/styles.css`

### Backend (`backend/app/`)
Strict 4-layer architecture enforced by [`backend/.importlinter`](backend/.importlinter):
- **`domain/`** — Framework-free Pydantic schemas (`models.py`), compatibility rules, GLB validator, `Protocol` ports (`ports.py`), `ServiceError`, wiki title helpers
- **`adapters/`** — SQLite/Redis build & submission stores, Cloudflare R2, SFFWiki parser/adapter/auth/verifier, Blender/gltfpack converters & model jobs
- **`services/`** — Framework-free application orchestration (`submission_services.py`)
- **`api/`** — FastAPI transport (`main.py`, `submission_api.py`, `submission_auth.py`, `http_guards.py`, `export_openapi.py`)
- Top-level Blender CLI scripts (`render_model.py`, `render_glb_preview.py`, `convert_model.py`) and `config.py` remain at `backend/app/` for renderer Docker/CLI entrypoints.

### Asset & Ops Scripts (`scripts/`)
Organized by role — see [`scripts/README.md`](scripts/README.md):
- `ops/` — Sync, R2 publish, verify, precompress, optimize, preview rendering, datum normalization
- `builders/` — Individual case/GPU/cooler/PSU 3D GLB build scripts
- `checks/` — Asset verification scripts
- `lib/` — Shared geometry/detail helpers
- `manifests/` — JSON asset/datum manifests

## Commands

```sh
# Frontend dev, typecheck, build & tests
npm ci
npm run dev
npm run build        # tsc --noEmit && vite build
npm test             # vitest run

# Backend lint, architecture boundary check & tests
cd backend
ruff check app tests
lint-imports --no-cache
pytest -q

# Export deterministic OpenAPI 3.1 schema (no DB/network required)
python -m app.api.export_openapi

# Model sync / publish pipeline
npm run sync:models
npm run verify:models:live
```

From the repository root you can also run `make studio-check` (`studio-lint`, `studio-build`, `studio-test`) or `make studio-openapi`.
