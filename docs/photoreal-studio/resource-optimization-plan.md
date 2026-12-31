# Resource plan for Build Studio photo renders

Scope: asset audit, integrator audit and render-worker design for `cycles_studio_rig.py`. GPU timings are from the companion report, `gpt63-optimization-report.md`. I ran no GPU renders and changed no tracked file.

Labels: **measured**, **source** (read in the Cycles 5.3.1 code), **projected** (arithmetic on measurements, not yet run).

## 1. Summary

**Samples and shading cost time. Path states cost memory. Triangles are third on both counts.** The brief expected geometry to dominate; the measurements say otherwise.

| # | Finding | Evidence | Action |
|---|---|---|---|
| 1 | Cycles fills free memory with path states: about 4.8 GB of the 7.4-8.7 GB peak | Source, 352 B per state | Set `CYCLES_CONCURRENT_STATES_MAX=4194304`. Projected saving 3.3 GB. **Speed effect untested** |
| 2 | Geometry costs little time. The Terra baseline used 14.4 CPU-seconds in a 119 s run | Measured | Do not expect a faster GPU phase from fewer triangles |
| 3 | Lean parts cut Terra from 1,166,134 to 473,119 triangles (-59%) and scene build from 4.3 to 2.3 s | Measured, not yet rendered | Use `lean/0.05/` after one A/B render |
| 4 | In T1, one hidden panel holds 2.1M of 3.29M triangles, and 0.06% of camera rays reach it | Measured | The fast rig already skips it |
| 5 | Bevel already switches itself off after diffuse bounces. AO never does | Source | Gate AO. Gating Bevel saves little |
| 6 | The fast rig's `Is Camera Ray` gate also removes Bevel and AO from everything **behind glass** | Source | Gate on bounce depth instead (3.2) |
| 7 | A warm worker saves about 1 s of start-up per job, not the render | Measured | Build it for safety and queueing. Speed comes from samples, lean parts and caching |

## 2. Assets

### 2.1 Where Terra's 1.17M triangles come from

Most published GLBs are meshopt-compressed, so file size hides the real load: SF1000 is 7.4 MB on disk and 17.3 MB decoded.

| Part | Triangles in scene | Share | In objects the camera never sees |
|---|---:|---:|---:|
| SF1000 | 323,752 | 28% | 175,646 |
| B850-I | 256,416 | 22% | 86,668 |
| AXP90-X47 | 176,582 | 15% | 664 |
| TCreate-Black, two modules | 168,200 | 14% | 35,664 |
| RTX5090FE | 120,164 | 10% | 118,332 |
| Terra, after hiding one side | 97,936 | 8% | 6,524 |
| Cables, NF-A12x15 | 23,084 | 2% | 0 |

Seen from the hero camera, 36% of all triangles belong to objects no camera ray reached (299,300 rays).

### 2.2 The meshes responsible

"Side" is the edge of an equilateral triangle with the median area. One pixel covers 0.36 mm in the Terra hero shot at 1920 px.

| Mesh | Triangles | Share of part | Side | What it is |
|---|---:|---:|---:|---|
| SF1000 `P06` exhaust panel | 122,328 | 38% | 0.08 mm | Rounded edges on every grille opening |
| AXP90 `54 copper fins` | 109,728 | 62% | 0.18 mm | 2,032 triangles per flat fin |
| B850-I `03 Solder side` | 60,060 | 23% | 0.37 mm | 1,440 solder joints on the back of the board |
| TCreate `Vented crown` | 58,004 each | 69% | 0.05 mm | Edge rounding, 1/7 of a pixel |
| B850-I `DDR5 A` and `B` | 79,960 | 31% | 0.13 mm | Contacts inside slots, covered by the RAM |
| SF1000 `V04-V06` coils | 32,244 | 10% | 0.75 mm | Windings inside the closed PSU |

Other parts: `NF-A12x25` has 291,222 triangles over 70 nodes, but only 112,966 are unique. `T1.glb` has 73,426 until its panels are punched. `hero_assembly.glb` has 108,176 and needs no work.

### 2.3 Lean copies

`lean_glb.mjs` writes reduced copies. Names, sockets, extras, materials and images stay as they are, so manifests only need a new path.

1. Decode, weld by position, then collapse edges within a 0.05 mm limit (meshoptimizer 1.3.0, bundled in `vendor/`).
2. Rebuild shading normals where a collapsed bevel would tilt a flat face.
3. Share identical meshes.
4. Skip logo textures, alpha-mapped panels, and smooth-shaded tubes that rely on their normals.

Measured against the originals with 60,000 surface samples per part:

| Part | Before | After | Cut | Distance p99 | Normal error p95 | Area over 10° |
|---|---:|---:|---:|---:|---:|---:|
| NF-A12x25 | 291,222 | 21,933 | 92% | 0.058 mm | 3.0° | 2.0% |
| TCreate-Black | 84,100 | 9,790 | 88% | 0.043 mm | 2.9° | 3.0% |
| AXP90-X47 | 176,582 | 45,462 | 74% | 0.041 mm | 4.5° | 1.9% |
| SF1000 | 323,752 | 87,400 | 73% | 0.047 mm | 1.5° | 1.5% |
| RTX5090FE | 120,164 | 60,611 | 50% | 0.050 mm | 1.0° | 1.5% |
| Terra | 120,638 | 68,950 | 43% | 0.060 mm | 2.3° | 1.9% |
| Atmos240-Black-Rad | 46,394 | 26,592 | 43% | 0.029 mm | 0.1° | 0.3% |
| B850-I | 256,416 | 177,646 | 31% | 0.043 mm | 1.4° | 2.4% |
| NF-A12x15 | 7,292 | 5,054 | 31% | 0.017 mm | 4.8° | 0.8% |
| MSI RTX 5080 | 49,846 | 45,773 | 8% | 0.010 mm | 0.0° | 0.5% |
| T1 | 73,426 | 71,358 | 3% | 0.030 mm | 0.0° | 0.8% |

- **Check normals, not only distance.** My first version passed the distance test but tilted normals by more than 10° over 56% of the AXP90. That would have shown as gradients on flat metal.
- "Zero visible impact" is **not proven yet**. The geometry error is about 1/6 of a pixel, but nobody has rendered the lean parts. Run the A/B in section 7 first.
- Use originals or `lean/0.03/` for close-ups. At 0.05 mm per pixel, the 0.05 mm limit is a full pixel.
- Do not delete hidden parts automatically. Only 55,560 Terra triangles were never reached within two bounces, and that set changes with every camera.

Memory gain is modest. Comparing the two rigs across both scenes gives about 290 B per triangle, so the Terra cut is worth roughly 0.2 GB.

## 3. Shaders and integrator

### 3.1 What Bevel and AO really cost

| | Bevel, 6 samples | AO, 4 samples |
|---|---|---|
| Camera hit | 6 rays, up to 4 hits each | 4 rays |
| After a diffuse bounce | **0**: `bevel.h` returns early below a ray pdf of 8, and diffuse peaks at 0.32 | 4 rays, every bounce |
| After a glossy bounce | Depends on roughness, below | 4 rays |
| When radius or distance is 0 | Returns early | Returns early |

Share of glossy bounces after which Bevel still runs (computed for GGX):

| Roughness of the reflecting surface | Facing | 53° | 73° |
|---|---:|---:|---:|
| 0.18, bare metal and copper | 68% | 75% | 82% |
| 0.26, fins | 32% | 48% | 63% |
| 0.36, dark anodized | 0% | 0% | 28% |
| 0.47, light anodized | 0% | 0% | 0% |

- **Beveled edges matter in reflections** only when seen in polished nickel, copper or hubs. Those areas are small here, so gating is safe.
- **AO in bounces** only darkens the colour of indirect light, within 2.2 mm of a seam and by at most 35%. Gating it is safe.
- **Multiply the radius and distance, not the result.** Mixing the node's output with a factor of 0 still traces the rays.
- Any material containing either node uses the slower ray-tracing shade kernel, even when gated. For Quick Preview, leave the nodes out entirely.

### 3.2 Fix the gate for glass cases

`Is Camera Ray` is false after passing through a glass panel, so interiors of glass-sided cases lose their edge highlights. Alpha-mapped panels are not affected. Use bounce depth:

```python
path = g.node("LightPath")
direct = g.math("SUBTRACT", 1.0, g.math("ADD", path.outputs["Diffuse Depth"], path.outputs["Glossy Depth"]), clamp=True)
# AO:    "Distance": g.math("MULTIPLY", direct, 2.2 * MM)
# Bevel: "Radius":   g.math("MULTIPLY", direct, bevel_mm * MM)
```

It equals the current gate for opaque builds and stays on through glass. I have not rendered it.

### 3.3 Drop the surface grain in full-product shots

At 0.36 mm per pixel, grain of 0.18-0.45 mm is about pixel-sized or smaller. Its whole effect is a roughness change from 0.3600 to 0.3607 on anodized parts, and less elsewhere. It still evaluates noise on every hit. Skip the `grain` bump when a pixel is larger than half the grain size, and keep it for close-ups. Keep the orange peel, which is 2.6-9 mm wide.

### 3.4 Perforations

Each hole costs **8n + 4 triangles**, where n is the number of outline points: two sheet faces plus three wall rings.

| Sheet | Holes | Triangles per hole | Total |
|---|---:|---:|---:|
| T1 `P04 ITX mesh` | 14,729 | 143 | 2,106,256 |
| T1 lid and base vents | 931 each | 204 | 189,936 each |
| MSI `Perf_Mesh` | 180 | 132 | 23,772 |

- **Triangulation time:** about 2.4 s for the ITX sheet, 0.2-0.3 s for a vent.
- **Vents still have 25 points per hole** in the fast rig. With 16 points the outline error is about 0.05 mm, or 0.14 pixels, and the sheet costs 35% less.
- **Drop the back chamfer** first, for 6n + 4. Keep the front one: it catches the light that makes holes read as real.
- **Do not remove the back face.** It is visible through open cases and blocks light.
- **Cache:** the fast rig's `.npz` cache is keyed correctly and cuts punching from 0.89 to 0.25 s. It has no size limit, so delete files unused for 30 days. A build takes about 2 MB.
- **Hidden sheets:** the fast rig keeps the alpha mask for panels within 8 mm of the table. My visibility test supports that for this view.

### 3.5 `develop()`

| Version, 1920 × 1080 | Time | Array peak | Process peak |
|---|---:|---:|---:|
| Original: float64, whole-frame copies, 5 kept blur rows | 1.13 s | 863 MB | 1,442 MB RSS |
| Fast rig: float32 | 0.93 s | 217 MB | 720 MB RSS |
| `develop_stream.py`: strips, outside Blender | 1.00 s | - | **254 MB RSS, 126 MB footprint** |

With grain off, the streaming version matches the original at 69.5 dB PSNR on both scenes. The grain has the same statistics but a different pattern. Because it needs no Blender, it can run while the GPU starts the next job.

### 3.6 EEVEE

| Needed for our shots | EEVEE in 5.3 |
|---|---|
| Rounded edges from the Bevel node | Not supported |
| Bow-tie highlight on spun hubs | Anisotropic BSDF not supported |
| Seam grime (AO, Only Local) | Not supported |
| Hole walls, deep crevices | Rays trace the depth buffer, so surfaces hidden from the camera cannot bounce light |
| Softbox `spread` of 160° | Not supported, so light falloff changes |

**Not suitable for photos, reasonable for a framing preview.** It could show pose, crop and colour with modelled bevels and a painted hub highlight. I found no measurement to support 2-3 s per image on the M2. It also uses the same GPU, so it must go through the same queue. The browser view already covers this need, so I would not build it now.

## 4. Quality presets

Sampling fits a simple model on the M2: about 3 s fixed, plus 0.39 s per sample for Terra and 0.21 s for T1. Times below assume a warm worker, lean parts and streaming development.

| | Quick Preview | Fast Photo | Master Print |
|---|---|---|---|
| Use | Framing, colour, layout | Default download and wiki image | Final hero image, print |
| Size | 960 × 540 | 1920 × 1080 | 2560 × 1440 |
| Samples, threshold, minimum | 32, 0.06, 4 | 40, 0.045, 6 | 64, 0.025, 16 |
| Bounces: total, diffuse, glossy | 4, 2, 2 | 6, 3, 3 | 6, 3, 3 |
| Bevel / AO samples | none | 3 / 2 | 6 / 4 |
| Grain bump | off | off in full-product shots | on |
| Parts | lean 0.05 | lean 0.05 | lean 0.03 |
| Denoiser prefilter | Fast | Accurate | Accurate |
| **Projected time, T1 / Terra** | **8 / 8 s** | **16 / 22 s** | **39 / 53 s** |

- Measured cold runs at 40 samples: 17.1 s for T1 and 25.8 s for Terra, at SSIM 0.996-0.997.
- Builds with glass keep the original 10-bounce budget and will be slower.
- For Master, set `cycles.tile_size = 4096`. The default of 2048 splits a 2560-pixel frame into tiles.
- At 112 samples Master would take 59-83 s. Offer that for overnight batches only.

## 5. Warm render worker

`render_worker.py` and `render_queue.py` implement this.

```text
jobs (JSON lines) -> render_queue.py -> cache hit? -> PNG
                         | one job at a time
                         v
                   render_worker.py, inside Blender -> linear EXR -> develop_stream.py (CPU) -> PNG
                                                                      runs beside the next render
```

| Risk | Guard | Default |
|---|---|---|
| Two GPU jobs crash WindowServer | One queue per machine, plus the rig's own GPU lock | - |
| Memory exhaustion | Path-state cap | 4,194,304 |
| | Kill above a limit. Uses macOS footprint, because RSS misses Metal: 2.0 against 8.5 GB | 10.5 GB |
| | Kill at critical system memory pressure | level 4 |
| Slow leaks | Restart after a high peak or a job count | 9 GB, 50 jobs |
| Hangs | Timeout | 180 s |
| Cycles reports success after a GPU failure | Scan the log, retry once in a new process | - |
| Bad manifest | Report, do not retry | - |

The cache key covers the rig, the options, the manifest and the content of every GLB, so replacing a model invalidates its images.

**What staying warm saves (measured):** Blender starts in 0.7 s. Terra's scene build stayed at 4.1-4.3 s on repeats and drops to 2.3 s with lean parts, because the rig rebuilds the scene for each job. `use_persistent_data` did not speed up a second angle on T1 (11.2 and 11.3 s). For several angles of one build, send one job with `--azimuths`: the second image then took 12.9 s for T1 and 19.9 s for Terra, against 17.1 and 25.8 s cold.

**Two traps for anyone extending this:**
- The fast rig's `ASSETS` table points at objects that a factory reset frees. The worker clears it before each job.
- The caller passes `--tint` and `--exposure` twice, once in `argv` and once in `develop`, because development runs separately.

**Tested:** six supervisor tests with a fake worker cover warm reuse, caching, crash, silent GPU failure, timeout, memory limit, bad job and recycling. The real worker ran three builds and one bad job in Blender with rendering stubbed. **Not tested:** a real GPU render through the queue, and Linux.

## 6. Throughput and cost

Example: Fast framing at 64 samples, averaged over both scenes. M2 rows are measured. Cloud rows are **projected** from Blender Open Data medians, and assume 2.3 s of scene build and 1.5 s of fixed render overhead.

| Machine | Seconds per photo | Photos per hour | $ per 1,000 | With 40% cache hits | Always on, per month |
|---|---:|---:|---:|---:|---:|
| M2, original rig, cold | 89 | 40 | owned | - | - |
| M2, fast rig, cold | 31 | 116 | owned | - | - |
| M2, warm and lean (projected) | 28 | 129 | owned | - | - |
| RTX 4000 Ada, RunPod secure, $0.26/h | 5.5 | 655 | $0.40 | $0.24 | $190 |
| L4, GCP spot, $0.28/h | 5.9 | 610 | $0.46 | $0.28 | $206 |
| L4, GCP on demand, $0.71/h | 5.9 | 610 | $1.16 | $0.70 | $516 |
| RTX 4090, RunPod secure, $0.69/h | 4.5 | 809 | $0.85 | $0.51 | $504 |

- **An RTX 4090 is poor value here.** It samples 2.6 times faster than the RTX 4000 Ada but finishes only 1.2 times sooner, because scene build dominates.
- **Idle time is the real cost.** 1,000 photos keep an RTX 4000 Ada busy for 1.5 hours, against 730 hours of rent per month. Use the M2 or a scale-to-zero service until volume is steady.
- Per-photo prices assume a fully busy GPU and exclude storage, traffic and serverless cold starts.
- Prices come from search snapshots that disagreed with each other. Check the live pages before budgeting. The L4 score rests on eight results.

**Recommendation:** run the queue on the M2 now, when nobody is using the desktop. If demand grows, move to an RTX 4000 Ada.

## 7. Next steps

GPU runs still needed, one at a time, from `outputs/photoreal-study`:

```bash
S="--preset fast-photo --samples 40 --threshold .045 --min-samples 6 --cache-dir opt/cache"
# 1. Memory cap: compare time and peak footprint with speed_terra (19.3 s render, 7.79 GB)
CYCLES_CONCURRENT_STATES_MAX=4194304 bash opt/run cap_terra $S
# 2. Lean parts: compare with speed_terra.png
bash opt/run lean_terra $S --assembly opt/terra-jade-copper-lean.json
bash opt/compare opt/speed_terra.png opt/lean_terra.png opt/lean_compare.png
```

1. Run both. Accept the lean parts if SSIM stays above 0.995 and the crops show no gradients on fins or flat panels. If the cap costs more than about 5% in time, try 8388608.
2. Put the glass-safe gate (3.2) and the grain rule (3.3) into the fast rig, then test one glass-sided case.
3. Render one job through `render_queue.py`, then connect it to the backend.
4. Ask asset authors for 0.1 mm or coarser edge rounding, and no geometry inside closed PSUs or covered slots.

## Files

| File | Purpose |
|---|---|
| `glb_audit.py`, `glb_audit.json` | Audit of 73 GLBs, plain Python with its own meshopt decoder, about 6 s |
| `scene_audit.py`, `scene_terra.json`, `scene_t1.json` | Triangles and visibility in an assembled scene |
| `lean_glb.mjs`, `lean_check.py`, `lean_all.sh`, `lean/` | Lean parts, their checks and results |
| `terra-jade-copper-lean.json`, `t1-reference-lean.json` | Manifests that use the lean parts |
| `develop_stream.py` | Streaming development |
| `render_worker.py`, `render_queue.py`, `test_render_queue.py` | Warm worker, supervisor, tests |
| `integrator_math.py`, `state_size.py`, `cost_model.py` | The calculations behind sections 1, 3, 4 and 6 |

## Sources

Cycles 5.3.1: kernel source shipped with Blender (`svm/bevel.h`, `svm/ao.h`, `integrator/state_template.h`), [device queue](https://raw.githubusercontent.com/blender/blender/v5.3.1/intern/cycles/device/queue.cpp), [Metal queue](https://raw.githubusercontent.com/blender/blender/v5.3.1/intern/cycles/device/metal/queue.mm). EEVEE: [node support](https://docs.blender.org/manual/en/latest/render/eevee/limitations/nodes_support.html), [limitations](https://docs.blender.org/manual/en/latest/render/eevee/limitations/limitations.html). Speed: [Blender Open Data](https://opendata.blender.org/). Prices: [RunPod](https://www.runpod.io/gpu-pricing), [Google Cloud](https://cloud.google.com/products/compute/pricing/accelerator-optimized?region=us-central1).
