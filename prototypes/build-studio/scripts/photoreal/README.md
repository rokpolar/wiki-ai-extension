# Photorealistic Cycles Studio Renderer (`scripts/photoreal/`)

Cross-platform headless Blender 5.3+ Cycles studio rendering pipeline for SFFWiki Build Studio assemblies and standalone `.glb` hardware assets (macOS Apple Silicon, Windows, Ubuntu Linux).

[Terra and T1 setup and render commands](../../../../docs/photoreal-studio/README.md)

## Automatic wiring

Set `"cables": "auto"` in a single-chassis GLB assembly. Install Build Studio dependencies with `npm ci` in the Studio root before installing this folder's optimizer. Blender invokes Node once per assembly and imports the cable meshes before posing the case. The renderer still accepts manual waypoint arrays. See the [wiring guide](../../../../docs/photoreal-studio/wiring.md) for options, example builds and limitations.

## Components

| File | Purpose |
| --- | --- |
| `hw_profile.py` | Cross-platform OS × GPU detector & Cycles policy solver (macOS Metal, NVIDIA OptiX/CUDA, AMD HIP/HIP-RT, Intel oneAPI/Embree GPU, CPU fallback, cross-OS locks & RSS) |
| `render_xplat.py` | Pre-launch environment & safety wrapper (sets macOS path-state cap, cache paths, GPU lock, silent OOM/TDR log detection & progressive fallback) |
| `cycles_studio_rig_xplat.py` | Studio cyclorama, softbox + negative-fill lighting, automatic 3D perforation punching + disk cache, glass-safe Bevel/AO shading, AgX + OIDN |
| `opus56_device_pick.py` | Reference single-device Cycles picker with driver-OK flag verification |
| `develop_stream.py` | Streaming low-RAM EXR → PNG development (cuts post-processing peak RAM ~5.7×) |
| `render_worker.py`, `render_queue.py` | Persistent warm Blender worker & crash/timeout/OOM supervisor |
| `lean_glb.mjs` | GLB polygon/memory pre-optimizer (preserves silhouette within ≤0.06 mm) |
| `compare_quality.py` | Quantitative PSNR / SSIM / 8× amplified diff comparison utility |
| `test_hw_profile.py`, `test_render_queue.py` | Pure-Python unit & supervisor test suites |

## Quickstart

Run from the repository root. The model preparation step installs its own pinned meshoptimizer version in this tooling directory.

```bash
npm ci --prefix prototypes/build-studio/scripts/photoreal
npm run models --prefix prototypes/build-studio/scripts/photoreal

# Dry-run detected hardware profile on macOS / Ubuntu
python3 prototypes/build-studio/scripts/photoreal/render_xplat.py --print-profile

# Render a standalone GLB or Build Studio assembly manifest
python3 prototypes/build-studio/scripts/photoreal/render_xplat.py \
  --device auto --view hero-34 --preset fast-photo \
  --cache-dir /tmp/sff-perf-cache --out /tmp/preview.png \
  prototypes/build-studio/scripts/photoreal/examples/models/T1.glb
```

```powershell
# Windows (PowerShell)
py -3 prototypes\build-studio\scripts\photoreal\render_xplat.py --print-profile
```

## Tests

```bash
cd prototypes/build-studio/scripts/photoreal
python3 -m unittest -v test_hw_profile.py test_render_queue.py
```

## Architecture & Benchmarks

See [`docs/photoreal-studio/`](../../../../docs/photoreal-studio/):
- [architecture-analysis.md](../../../../docs/photoreal-studio/architecture-analysis.md)
- [resource-optimization-plan.md](../../../../docs/photoreal-studio/resource-optimization-plan.md)
- [cross-platform-matrix.md](../../../../docs/photoreal-studio/cross-platform-matrix.md)
- [m2-optimization-benchmarks.md](../../../../docs/photoreal-studio/m2-optimization-benchmarks.md)
- [cross-platform-verification.md](../../../../docs/photoreal-studio/cross-platform-verification.md)
