# Cycles cross-platform verification

**All six measured images cleared SSIM 0.995.** Terra Metal was fastest at 31.559 s. T1 Metal cleared the threshold by 0.000421.

**No equal-SSIM benefit from OpenPGL was demonstrated.** Guiding at 24 spp saved 2.228 s against 40 spp unguided but gave up 0.000507 SSIM. At 32 spp it was slower and still scored lower. At matched 24 spp, guiding cost an extra 18.800 s (+40.6%) and 1.210 GB while reducing SSIM by 0.000073. The fastest passing CPU configuration was `--device cpu --guiding off --samples 24`. For greater quality margin use 40 unguided. Timing variance and thermal effects were not isolated.

The revised `--guiding auto` keeps guiding off at every CPU sample cap. Use `--guiding on` to opt into OpenPGL. The measurements below predate the Python-only audit fixes. No Blender process ran during this revision.

I inspected the amplified differences in [Terra Metal](compare_metal.png), [CPU comparison](xplat_compare_cpu_guiding.png) and [T1](t1_diff.png). The CPU rows show off40, on24 and on32 from top to bottom with the render on the left and 8× absolute RGB error on the right. Residuals concentrate around fan edges, mesh and case outlines. The lower-cap guided shots also show faint mottling on the large panel. No missing panels or gross framing changes were visible.

## Measured locally

| Image | SPP cap | Wall s | Peak bytes | PSNR dB | SSIM | ≥ 0.995 |
|---|---:|---:|---:|---:|---:|---|
| [metal.png](metal.png) | 64 | 31.559 | 3,830,782,464 | 45.338570 | 0.996322192 | Pass |
| [off40.png](off40.png) | 40 | 67.360 | 2,085,298,112 | 44.829398 | 0.996020319 | Pass |
| [on24.png](on24.png) | 24 | 65.132 | 3,330,943,296 | 44.123339 | 0.995513176 | Pass |
| [on32.png](on32.png) | 32 | 88.084 | 3,492,260,160 | 44.562359 | 0.995760328 | Pass |
| [off24.png](off24.png) | 24 | 46.332 | 2,120,556,544 | 44.293915 | 0.995586406 | Pass |
| [t1.png](t1.png) | 64 | 20.430 | 3,558,841,280 | 43.073073 | 0.995420656 | Pass |

## Evidence and limits

- macOS 15.7.7, Apple M2, 16 GiB unified memory, Blender 5.3.1. Each row is a single sequential run. Wall time spans Blender launch through exit, including scene construction, rendering and development. The launcher measured elapsed time and macOS `/usr/bin/time -l` measured Blender peak physical footprint in bytes. RSS and GPU allocation are different metrics. The preliminary warmup wrapped Python and its footprint is excluded.
- Terra used the lean manifest, hero-34, 1920×1080. T1 used the lean manifest, flat-open-studio, 1700×956. Adaptive threshold 0.035, minimum 8. Samples are upper bounds. The CPU used seven threads. Metal used 4,194,304 concurrent states, a 2048 tile and MetalRT off. The previous 3.63 GB result used 40 samples, threshold 0.045 and minimum 6. This run uses the fast-photo preset and does not remeasure the uncapped comparison.
- `metrics.py` uses the existing `../compare_quality.py` implementation on original size PNGs. PSNR uses RGB MSE and SSIM uses luminance with an 11×11 window. References are `../base_terra.png` and `../base_t1.png`. Raw scores are in metal.jsonl, cpu.jsonl and t1.jsonl. Each image has a matching log.
- Blender RNA in `rna.txt` shows `metalrt` (OFF/ON/AUTO), `use_oneapirt`, `use_hiprt`, `use_auto_tile`, `tile_size`, `use_guiding` and the denoising fields. The bundled Cycles add-on identifies oneAPI RT as Embree GPU. OpenPGL support was true. CPU OIDN used RGB_ALBEDO_NORMAL, ACCURATE, HIGH. The final GPU selection checks Blender's driver and RT/OIDN capabilities. T1 exercised that extra check after the original Terra run.
- `check_gate.py` and `gate.log` verify both generated shader connections in Blender. The clamped factor is 1 − (Diffuse Depth + Glossy Depth). Transmission and transparent depth do not enter the calculation. Both assemblies reported glass=False, so images through glass remain unverified.
- The launcher serializes cooperating jobs with the fast rig's temporary lock name. Independent Blender processes can bypass it. It scans native and outer logs, retries GPU failures with smaller tiles, pinned states and CPU denoising (OptiX switches to CUDA), then attempts CPU. A process exit or missing render report also triggers recovery. The mock recovery test injects silent OOM with a successful exit. No actual driver hang was induced.
- Cache hints use LOCALAPPDATA on Windows, Library/Caches on macOS and XDG_CACHE_HOME or ~/.cache on Linux. Existing overrides are respected. OptiX and SYCL cache reuse depends on the installed runtime. Metal uses Blender's native cache. No cold/warm kernel compilation comparison was performed.
- Windows and Ubuntu were simulated. PCI marketing names, driver versions, ROCm access, device support and sandbox file visibility vary. Unknown models can fall back to CPU. Unreported discrete memory gets a conservative 4 GiB budget. A working Blender backend remains necessary. State limits and tiles reduce risk but cannot guarantee freedom from memory exhaustion, WindowServer resets or WDDM timeout. SSIM is established only for the measured shots.

## Mocked policy matrix

All 58 Python tests passed. See `tests.log` and the [source audit](opus56-cross-platform-matrix.md). The following rules were verified with mocks.

- Zero in the States column means BASELINE, MIN and MAX are all unset, including inherited values. RTX 4060 and other Windows/Linux GPUs retain native queue sizing. MAX alone can increase concurrency. GPU retries set the three values together to 1,048,576 or 524,288 on small budgets and reduce tile size from 2048 to 256.
- Apple Silicon pins all three to 2,097,152 at 8 GiB or less and 4,194,304 above that. MetalRT uses AUTO. The RT column for Metal indicates expected behavior. Other Mac GPUs fall back to CPU.
- Arc B390 and Strix Halo are integrated. A discrete B580 wins against either. Ordinary Radeon iGPUs default to CPU. Explicit `--device hip` allows the 780M with RT off. Strix Halo uses HIP automatically. Intel(R) Graphics requires Cycles ONEAPI confirmation. The rig rejects device tuples with a false driver flag at index 8 and accepts older tuples without that field.
- The launcher no longer creates HIP_CACHE_DIR. The rig leaves the deprecated use_auto_tile property untouched. Linux probes cover missing KFD access and failed ROCm enumeration. GiB denotes host RAM for shared devices or VRAM for discrete cards.

| OS | Adapter | GiB | Backend | RT requested | States | Tile |
|---|---|---:|---|---|---:|---:|
| macOS | Apple M1 | 8 | metal | No | 2,097,152 | 2048 |
| macOS | Apple M2 | 16 | metal | No | 4,194,304 | 2048 |
| macOS | Apple M3 Pro | 32 | metal | Yes | 4,194,304 | 2048 |
| Windows | Intel UHD Graphics | 16 | cpu | No | 0 | default |
| Ubuntu | Intel Iris Xe | 16 | cpu | No | 0 | default |
| Windows | Intel Arc Graphics Meteor Lake | 16 | oneapi | Yes | 0 | 2048 |
| Ubuntu | Intel Arc 140V Lunar Lake | 32 | oneapi | Yes | 0 | 2048 |
| Windows | Intel Arc A770 | 16 | oneapi | Yes | 0 | 2048 |
| Ubuntu | Radeon Vega 8 | 16 | cpu | No | 0 | default |
| Windows | AMD Radeon 680M | 8 | cpu | No | 0 | default |
| Windows | AMD Radeon 780M | 16 | cpu | No | 0 | default |
| Ubuntu | AMD Radeon 890M | 32 | cpu | No | 0 | default |
| Ubuntu | AMD Radeon RX 5700 | 8 | hip | No | 0 | 2048 |
| Windows | Radeon RX 6600 | 8 | hip | Yes | 0 | 2048 |
| Ubuntu | AMD Radeon RX 7800 XT | 16 | hip | Yes | 0 | 2048 |
| Windows | Radeon RX 9070 | 16 | hip | Yes | 0 | 2048 |
| Windows | NVIDIA GTX 1660 | 6 | cuda | No | 0 | 2048 |
| Ubuntu | NVIDIA RTX 3060 | 12 | optix | Yes | 0 | 2048 |
| Windows | NVIDIA RTX 4060 | 8 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA RTX 4090 | 24 | optix | Yes | 0 | 2048 |
| Windows | Intel Arc Graphics+NVIDIA RTX 4060 | 8 | optix | Yes | 0 | 2048 |
| Ubuntu | Radeon 780M+NVIDIA RTX 3060 | 12 | optix | Yes | 0 | 2048 |
| Ubuntu | CPU only | 16 | cpu | No | 0 | default |
| Ubuntu | NVIDIA L4 | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | Tesla T4 | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA A10 | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA A100-SXM4-40GB | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA L40 | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA H100 | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA Quadro RTX 5000 | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA RTX A6000 | 16 | optix | Yes | 0 | 2048 |
| Ubuntu | NVIDIA GeForce MX450 | 16 | cuda | No | 0 | 2048 |
| Ubuntu | Quadro P4000 | 16 | cuda | No | 0 | 2048 |
| Ubuntu | Tesla P100 | 16 | cuda | No | 0 | 2048 |
| Ubuntu | AMD Radeon PRO W7900 | 16 | hip | Yes | 0 | 2048 |
| Ubuntu | Radeon PRO W7800 | 16 | hip | Yes | 0 | 2048 |
| Ubuntu | Radeon PRO W6800 | 16 | hip | Yes | 0 | 2048 |
| Ubuntu | Radeon 8040S | 16 | hip | Yes | 0 | 2048 |
| Ubuntu | Radeon 8050S | 16 | hip | Yes | 0 | 2048 |
| Ubuntu | Radeon 8060S | 16 | hip | Yes | 0 | 2048 |
| Ubuntu | Radeon 8065S | 16 | hip | Yes | 0 | 2048 |
| Ubuntu | Intel(R) Arc(TM) B390 GPU | 16 | oneapi | Yes | 0 | 2048 |
| Ubuntu | Intel(R) Graphics | 16 | oneapi | Yes | 0 | 2048 |
| Ubuntu | AMD Radeon 610M | 16 | cpu | No | 0 | default |
| macOS | Radeon Pro 5500M | 16 | cpu | No | 0 | default |
| Ubuntu | RX 7800 XT without KFD access | unknown | cpu | No | 0 | default |

## Reproduce

Run from the repository root with Python 3.10+ and Blender 5.3.1. The lean manifest resolves its GLBs relative to its own location. The launcher prints a plan before Blender checks actual device support. Use `--print-profile` alone for a dry run. Set `BLENDER` to an executable path to override discovery.

### macOS (zsh or bash)

```bash
cd outputs/photoreal-study/opt/xplat
python3 render_xplat.py --print-profile
bash bench.sh metal off40 on24 on32
/Applications/Blender.app/Contents/Resources/5.3/python/bin/python3.13 metrics.py off40 on24 on32
```

### Windows (PowerShell)

```powershell
Set-Location outputs/photoreal-study/opt/xplat
py -3 render_xplat.py --device auto --assembly ../terra-jade-copper-lean.json --view hero-34 --azimuth -40 --elevation 17 --lens 58 --fstop 7.1 --fill 0.80 --tint neutral --exposure 0.25 --led 0 --size 1920x1080 --cache-dir cache --out windows.png
```

### Ubuntu (bash)

```bash
cd outputs/photoreal-study/opt/xplat
python3 render_xplat.py --device auto --assembly ../terra-jade-copper-lean.json --view hero-34 --azimuth -40 --elevation 17 --lens 58 --fstop 7.1 --fill 0.80 --tint neutral --exposure 0.25 --led 0 --size 1920x1080 --cache-dir cache --out ubuntu.png
```

Replace `--device auto` with `--device cpu --guiding off --samples 40` for the CPU control or `--device cpu --guiding on --samples 24` for OpenPGL. Other backend choices are metal, optix, cuda, hip and oneapi. Run `python3 -m unittest -v` in this directory for the pure Python suite.

