# SFFWiki Build Studio

Interactive 3D SFF PC build configurator, multi-case comparison viewer, embeddable wiki turntable, and community 3D GLB model intake pipeline.

## Architecture

### Frontend (`src/`)
- **`src/engine/`** — Three.js PBR 3D engine organized by domain:
  - Top-level facades: `StudioEngine.ts` (full configurator), `EmbedEngine.ts` (lightweight wiki embed turntable)
  - `core/` — Shared `ViewportRuntime`, `sceneSetup`, `RenderLoopController`, `PointerInteractionController`, `ComparisonCoordinator`, GPU profile, mesh batching, disposal
  - `domain/` — Polymorphic `CaseProfile` hierarchy (`caseProfiles.ts`), `caseRegistry`, `hardwareCatalog`, `presets`, `multiCaseCompare`, `glbValidator` (`glb/`), datum specs, types
  - `assembly/` — Case loader, 6-DoF mating & variable mounting, hardware mounter, socket overlay/manager, 3D cable router, AIO tubes, procedural hardware (`procedural/`)
  - `rendering/` — Case materials/paint, PBR textures, `EnvironmentController`, studio environment/rooms/lighting, interior RGB lighting, GPU pathtracer (`pathtracer/`) & tiled SSAA snapshots
  - `simulation/` — `AirflowAndMotionController`, airflow analysis/particles, concentric fan rotor animation, RGB zones, power button, exploded view animation
- **`src/state/studioStore.tsx`** — Unidirectional React Context + pure `studioReducer` (`StudioProvider`, `useStudioState`, `useStudioDispatch`, `useStudioActions`)
- **`src/hooks/`** — Engine boot, build persistence, case switch, multi-case comparison, sandbox preview, socket picker, toast
- **`src/components/`** — Studio shell & `LegalNoticeModal` (`studio/`), model validator/submission modal (`sandbox/`), embed viewer (`embed/`), and focused controls
- **`src/api/`** — Domain HTTP clients (`client.ts`, `catalogApi.ts`, `buildsApi.ts`, `submissionsApi.ts`) re-exported via `studioApi.ts`
- **`src/styles/`** — Ordered CSS cascade partials imported by `src/styles.css`

### Backend (`backend/app/`)
Strict 4-layer architecture enforced by [`backend/.importlinter`](backend/.importlinter):
- **`domain/`** — Framework-free Pydantic schemas (`models.py`), compatibility rules, GLB validator, `Protocol` ports (`ports.py`), `Actor`/`SubmissionAuthPort` (`auth_types.py`), `ServiceError`, wiki title helpers
- **`adapters/`** — SQLite/Redis build & submission stores, Cloudflare R2, SFFWiki parser/adapter/auth/verifier, Blender/gltfpack converters & model jobs
- **`services/`** — Framework-free application orchestration (`submission_services.py`)
- **`api/`** — FastAPI transport (`main.py`, `submission_api.py`, `submission_auth.py`, `http_guards.py`, `export_openapi.py`)
- Top-level Blender CLI scripts (`render_model.py`, `render_glb_preview.py`, `convert_model.py`), their Cycles device helper (`cycles_device.py`) and `config.py` remain at `backend/app/` for renderer Docker/CLI entrypoints.

### Asset & Ops Scripts (`scripts/`)
Organized by role — see [`scripts/README.md`](scripts/README.md):
- `ops/` — Sync, R2 publish, verify, precompress, optimize, preview rendering, datum normalization, OpenAPI ↔ frontend API contract check (`check-api-contracts.mjs`)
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

# Backend lint, architecture boundary check, typecheck & tests
cd backend
ruff check app tests
lint-imports --no-cache
mypy --no-incremental app
pytest -q

# Export deterministic OpenAPI 3.1 schema (no disk DB/network required) & verify frontend contract parity
python -m app.api.export_openapi
node ../scripts/ops/check-api-contracts.mjs

# Model sync / publish pipeline
npm run sync:models
npm run verify:models:live
```

### Offline renderer device

`studio_renderer` picks its Cycles device from `STUDIO_RENDER_DEVICE`:

| Value | Device |
| :--- | :--- |
| `auto` (default) | First available of OptiX, CUDA, HIP, Metal, oneAPI; otherwise the CPU |
| `cpu` | CPU, without looking for a GPU |
| `optix`, `cuda`, `hip`, `metal`, `oneapi` | That backend; the CPU when it has no device |

The first lines of each job's `render.log` that start with `[studio-render]` name the device used. The CPU fallback applies when the device is chosen; a GPU that fails during a render fails that job. The first GPU render may spend a minute or more compiling kernels (jobs time out after 180 s), so render once after starting a GPU renderer. The default image (Debian's Blender) renders on the CPU. For an x86_64 host with an NVIDIA GPU, install the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), place `deploy/docker-compose.gpu.yml` and `deploy/Dockerfile.renderer.gpu` next to the deployed `docker-compose.yml`, and add the override:

```sh
docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile render up -d --build studio_renderer
```

From the repository root you can also run `make studio-check` (`studio-lint`, `studio-build`, `studio-test`, `studio-contracts`) or `make studio-openapi`.
