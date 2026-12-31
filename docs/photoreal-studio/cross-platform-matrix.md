# Cross-platform matrix for Build Studio photo renders

Blender 5.3.1 (build `6dba84d904e6`), 2026-12-31. I ran no renders and changed no tracked file.

Every claim carries one of these labels:

| Label | Meaning |
|---|---|
| **[S]** | Read in the shipped add-on or in the `v5.3.1` C++ source. The four kernel headers and two add-on files I compared match the installed app byte for byte |
| **[M]** | Measured on the M2 (10-core GPU, 16 GB), one run each, by GPT-6.3-Astra unless noted |
| **[O]** | Blender Open Data medians, downloaded today |
| **[D]** | Vendor documentation |
| **[P]** | Projection or policy. **Not tested on that hardware** |

Only Apple M2 is physically here. No Windows, Linux, Intel, AMD or NVIDIA result below is a measurement of ours.

## 1. What to change first

| # | Finding | Evidence | Action |
|---|---|---|---|
| 1 | `CYCLES_CONCURRENT_STATES_MAX` alone does not work as a cap outside M2 and newer Macs. On an RTX 4090, `MAX=1M` is ignored. On an RTX 4060, `MAX=4M` raises the count from 1M to 4M | [S], section 2.3 | Set it only on Macs. Elsewhere leave all three variables unset |
| 2 | `render_queue.py` sets `BASELINE` and `MAX` to 4M on every OS. That quadruples the default on small NVIDIA cards, which Cycles avoids because growth "causes TDR timeouts" | [S] `queue.cpp` | Default `--states` to 0 unless `sys.platform == "darwin"` |
| 3 | With an outdated GPU driver, `cycles_device.py` logs "GPU OPTIX" while Cycles silently renders on the CPU | [S] `blender/device.cpp` | Check field 8 of `_cycles.available_devices()` |
| 4 | `cycles_device.py` can pick a Ryzen desktop's 2-core iGPU. It scores 63, against 312 for a Ryzen 7 7700X | [S] + [O] | Use the CPU for integrated Radeons, except Strix Halo |
| 5 | Path guiding made the M2 CPU slower and no better | [M] 65 s against 46 s at 24 samples, SSIM 0.9955 against 0.9956 | Keep `use_guiding` off for these scenes |
| 6 | The 4M state cap on the M2 halves memory at no cost | [M] 7.79 to 3.77 GB, 25.8 to 23.2 s, SSIM 0.99682 both | Adopt it on 16 GB Macs |
| 7 | The browser path tracer sends up to 6 unmeasured tiles right after the shader compiles | [S] `progressiveLoop.ts:124` | Wait for `isCompiling` before timing (section 6) |
| 8 | `gpuProfile.ts` treats Arc A/B cards, RX 6800M, RX 7600S and Vega 64 as integrated | Ran the real file on 16 sample strings | Fix two patterns (section 6) |

A tested reference for items 3 and 4 is in `opus56_device_pick.py`. Its 11 checks use made-up device lists.

## 2. Verified Cycles 5.3.1 API

### 2.1 Names in the brief that do not exist

| Brief | Actual in 5.3.1 [S] |
|---|---|
| `use_metalrt` | `metalrt`: `OFF`, `ON`, `AUTO` (default) |
| `use_oneapi_embree_gpu` | `use_oneapirt`: bool, default on |
| `use_auto_tile` | Exists but does nothing: "Deprecated, tiling is always enabled" |

### 2.2 Properties

Preferences: `bpy.context.preferences.addons["cycles"].preferences`

| Property | Values (default first) | Note |
|---|---|---|
| `compute_device_type` | `NONE`, `CUDA`, `OPTIX`, `HIP`, `METAL`, `ONEAPI` | Lists only backends in the build. Others raise `TypeError`; this Mac offers `NONE` and `METAL` |
| `metalrt` | `AUTO`, `ON`, `OFF` | `AUTO` turns it on for M3 and newer |
| `use_hiprt`, `use_oneapirt` | `True` | Hardware ray tracing |
| `kernel_optimization_level` | `FULL`, `INTERSECT`, `OFF` | Metal only |
| `peer_memory` | `False` | NVLink |

Scene: `scene.cycles`

| Property | Values (default first) | Note |
|---|---|---|
| `device` | `CPU`, `GPU` | |
| `tile_size` | 2048 (8-8192) | |
| `denoiser` | `OPENIMAGEDENOISE`, `OPTIX` | `OPTIX` appears only with an OptiX device. DLSS is viewport only |
| `denoising_use_gpu` | `False` | Falls back to OIDN on the CPU if unsupported |
| `denoising_quality` | `HIGH`, `BALANCED`, `FAST` | |
| `denoising_prefilter` | `ACCURATE`, `FAST`, `NONE` | |
| `denoising_input_passes` | `RGB_ALBEDO_NORMAL`, `RGB_ALBEDO`, `RGB` | |
| `use_guiding` | `False` | CPU only |
| `guiding_distribution_type` | `PARALLAX_AWARE_VMM`, `DIRECTIONAL_QUAD_TREE`, `VMM` | **Ignored** unless the Cycles debug option and developer UI are both on |
| `auto_scrambling_distance` | `False` | **Ignored** with the default sampling pattern; needs `TABULATED_SOBOL`. The fast rig sets it at line 1408 to no effect |

`_cycles.available_devices(backend)` returns tuples: name, type, id, peer memory, hardware RT, GPU OIDN, OptiX denoiser, optimized, **driver OK**, DLSS. After `refresh_devices()`, the entries in `prefs.devices` do not carry the driver flag (checked here).

### 2.3 Environment variables, set before launch

| Variable | Backend | Effect [S] |
|---|---|---|
| `CYCLES_CONCURRENT_STATES_BASELINE`, `_MIN`, `_MAX` | All GPUs | Path states in flight |
| `CYCLES_CONCURRENT_STATES_FACTOR`, `_GROW_PERCENT`, `_RESERVE_PERCENT` | All GPUs | Fine tuning |
| `CYCLES_METALRT`, `CYCLES_METAL_SPECIALIZATION_LEVEL` | Metal | Override the preferences |
| `CYCLES_METAL_DISABLE_BINARY_ARCHIVES` | Metal | Turns off the kernel cache |
| `CYCLES_ONEAPI_MEMORY_HEADROOM` | oneAPI | Bytes kept free |
| `CYCLES_ONEAPI_ALL_DEVICES` | oneAPI | Allows unsupported GPUs. Do not use |
| `SYCL_CACHE_PERSISTENT`, `SYCL_CACHE_THRESHOLD`, `ONEAPI_DEVICE_SELECTOR` | oneAPI | Cycles already sets good values if they are unset |
| `CYCLES_CUDA_ADAPTIVE_COMPILE`, `CYCLES_HIP_ADAPTIVE_COMPILE` | CUDA, HIP | Need a compiler. Do not use |
| `CYCLES_CPU_NO_AVX2` | CPU | Debugging |
| `XDG_CACHE_HOME` | Linux, macOS | Moves the Cycles kernel cache |
| `OPTIX_CACHE_PATH`, `OPTIX_CACHE_MAXSIZE` | OptiX | Read by the NVIDIA driver [D] |

Cycles does not read `HIP_CACHE_DIR`, which `hw_profile.py` sets.

**Why the cap misbehaves.** `MAX` is raised to at least `MIN`. If the two are then equal, Cycles uses `BASELINE` and skips its check of free memory. `opus56-states-check.py` ports the function. Results in millions of states:

| GPU | Default | `MAX=1M` | `MAX=2M` | `MAX=4M` | All three = 1M |
|---|---:|---:|---:|---:|---:|
| RTX 4060 8 GB | 1.0 | 1.0 | **2.0** | **4.0** | 1.0 |
| RTX 4090 24 GB | 3.0 | **3.0, ignored** | 2.0 | **4.0** | 1.0 |
| GTX 1650 4 GB | 1.0 | 1.0 | **2.0** | **3.75** | 1.0 |
| M1 8 GB | 4.0 | **4.0, ignored** | **4.0, ignored** | 4.0 | 1.0 |
| M2 16 GB | 12.9 | 1.0 | 2.0 | 4.0 | 1.0 |

NVIDIA thread counts come from the CUDA guide as I know it, and free memory is assumed. A state takes 352 B on Apple Silicon; other GPUs use a different layout of similar size.

**Rule: to lower the count, set all three variables to the same value.** NVIDIA, AMD and Intel never grow past their default, so they need no cap.

## 3. Matrix: 3 OS × 5 hardware families

Settings shared by every cell: OIDN with `HIGH`, `ACCURATE`, `RGB_ALBEDO_NORMAL`; `tile_size` 2048; one device; no CPU beside the GPU.

### 3.1 Which GPUs Cycles accepts [S]

| Family | Accepted | Rejected, so CPU |
|---|---|---|
| Apple | M1 and newer, macOS 13+ | Every Intel Mac. This download is arm64 only |
| Intel iGPU | Arc graphics in Meteor, Lunar, Arrow and Panther Lake | UHD, Iris Xe: at most 96 units with 7 threads each |
| AMD iGPU | RDNA2 and newer: 610M, 680M, 780M, 890M, 8060S | All Vega (gfx9) |
| NVIDIA | Compute capability 5.0+, **driver 580+** | Older drivers are listed but not used |
| Radeon card | RX 5000 and newer | Vega 56/64, Polaris |

The 5.3 manual still gives lower driver minimums for OptiX (575) and Intel (101.5518). The code requires 580 and 101.8306.

### 3.2 macOS

| Hardware | Backend | Hardware RT | States | Notes |
|---|---|---|---|---|
| Apple Silicon | `METAL` | `metalrt=AUTO`: off on M1/M2, on for M3+ | Section 4.1 | GPU OIDN works |
| Intel iGPU, AMD iGPU, NVIDIA, Radeon | **None** | - | - | Use a render server, or Blender 4.5 LTS on the CPU [P] |

### 3.3 Windows 10/11

| Hardware | Backend | Hardware RT | GPU OIDN | Notes |
|---|---|---|---|---|
| UHD, Iris Xe | CPU | - | - | An i7-1165G7 scores only 40 [O], so prefer a server |
| Arc iGPU | `ONEAPI` | `use_oneapirt` on | Yes | Driver 101.8306+. 3-6× its own CPU [O] |
| Vega iGPU | CPU | - | - | |
| 610M, 680M, 780M, 890M | **CPU by default** | - | - | The CPU scores higher [O]. Allow HIP as an option |
| Strix Halo 8040S-8065S | `HIP` | `use_hiprt` on | Read field 5 | About 4× its own CPU [O] |
| GTX 10 | `CUDA` | - | **No**, Turing or newer | OIDN runs on the CPU |
| GTX 16 | `CUDA` | - | Yes | |
| RTX 20-50, data-centre cards | `OPTIX` | Always on | Yes | |
| RX 5000 | `HIP` | Off, Cycles disables it | No | OIDN runs on the CPU |
| RX 6000 | `HIP` | On | Read field 5 | The manual lists only RX 7000+ on Windows |
| RX 7000, 9000 | `HIP` | On | Yes | Adrenalin 24.9.1+; OIDN asks for 25.30+ |

### 3.4 Ubuntu 22.04, 24.04 and newer

| Hardware | Backend | Setup |
|---|---|---|
| UHD, Iris Xe, Vega | CPU | - |
| Arc iGPU and cards | `ONEAPI` | `intel-level-zero-gpu` or compute-runtime **26.09.37435+** and the Level Zero loader. That is newer than the 22.04 and 24.04 releases, so use Intel's packages. Cards need Resizable BAR [D] |
| 610M-890M | CPU by default | HIP works as an option with ROCm 6.3+ |
| Strix Halo | `HIP` | AMD lists Ryzen iGPUs on Ubuntu 26.04 only [D] |
| GTX 10/16 | `CUDA` | Driver 580+ |
| RTX, data centre | `OPTIX` | Driver 580+ |
| RX 5000 | `HIP`, no RT | Not on AMD's ROCm list; Blender ships kernels |
| RX 6000 | `HIP` + RT | Consumer cards are not on AMD's list; Blender ships kernels |
| RX 7000, 9000 | `HIP` + RT | Supported by AMD on 22.04.5, 24.04.5 and 26.04 |

### 3.5 Choosing one device

1. Drop devices whose driver flag is false.
2. Prefer a card over an iGPU. `_cycles.system_info()` reports the driver's own "integrated" flag. Names mislead: **Arc B390 is an iGPU**.
3. Among cards: OptiX, then CUDA, HIP, oneAPI.
4. Enable that one `id`. The current code enables every device of a backend, so a Ryzen iGPU joins a Radeon card.

Backend order alone is wrong for a Ryzen desktop with an Arc card: HIP comes first and picks the iGPU.

### 3.6 When to turn hardware RT off

| Backend | Turn off when |
|---|---|
| Metal | Never by hand; `AUTO` is right |
| OptiX | Cannot be turned off. Retry with `CUDA` |
| HIP | A render fails. Set `use_hiprt=False` for the retry |
| oneAPI | Same, with `use_oneapirt=False` |

On Linux, HIP-RT needs a file named exactly `libamdhip64.so`. Without it, Cycles silently renders without RT. Field 4 of the device tuple shows this.

## 4. Memory and crash protection

### 4.1 macOS

`states = clamp(largest power of two ≤ 0.10 × RAM / 352, 1M, 4M)`. Set `BASELINE`, `MIN` and `MAX` to it.

| RAM | States | Memory for states | Kill limit | Status |
|---|---:|---:|---:|---|
| 8 GB | 2,097,152 | 0.74 GB | 5 GB | [P] |
| 16 GB | 4,194,304 | 1.48 GB | 10.5 GB | **[M]** 3.77 GB peak |
| 24 GB | 4,194,304 | 1.48 GB | 16 GB | [P] |
| 32 GB+ | 4,194,304 | 1.48 GB | 20 GB | [P] Try 8M on Max or Ultra chips |

Without a cap, Cycles takes up to 16.8M states (5.9 GB). The cap did not slow the M2, so larger values need a measured gain first. Keep one GPU job per machine.

### 4.2 Windows timeouts (TDR)

Windows resets a GPU that delays a preempt request for 2 seconds.

- **States set the size of a GPU dispatch; `tile_size` does not directly.** The Blender manual suggests smaller tiles. They help only by limiting how many paths can be in flight, and small tiles also leave a fast GPU underused.
- **Leave the state variables unset.** The defaults already avoid growth for this reason.
- **After a failure,** retry in a new process: half the default states (all three variables), then hardware RT off, then the CPU.
- **Do not edit `TdrDelay`.** Microsoft says end users and applications should not.
- **Read video memory from `HardwareInformation.qwMemorySize`** in the registry. `AdapterRAM` is a 32-bit field and cannot report more than 4 GB.
- **iGPU memory:** Cycles leaves up to 4 GB of system memory unmapped, or half on smaller machines. Under 16 GB of RAM, prefer the CPU or a server [P].

### 4.3 Ubuntu without a display

**AMD**

```bash
sudo usermod -aG render,video "$USER"     # then log in again; services need SupplementaryGroups=render video
ls -l /dev/kfd /dev/dri/renderD*          # both must be readable and writable
ls /opt/rocm/lib/libamdhip64.so           # needed for HIP-RT
```

**Do not set `HSA_OVERRIDE_GFX_VERSION`.** Blender ships kernels for gfx1010-1012, 1030-1032, 1034-1036, 1100-1103, 1150-1153, 1200 and 1201, so the 680M, 780M and 890M need no disguise. Cycles picks the kernel by the reported name, so an override could load the wrong one [P]. It also cannot make Vega work.

**NVIDIA**

```bash
sudo systemctl enable --now nvidia-persistenced   # keeps the driver loaded between jobs
```

- CUDA and OptiX need no X server. Containers need `NVIDIA_DRIVER_CAPABILITIES=compute,graphics,utility` for OptiX [P].
- Persistence saves driver start-up time. It does not keep compiled kernels; the disk cache does.

**Kernel caches to keep on a persistent volume**

| Backend | First run | Cache |
|---|---|---|
| CUDA, HIP | Precompiled for listed GPUs | `$XDG_CACHE_HOME/cycles/kernels` only for local builds |
| OptiX | Driver compiles | Linux `/var/tmp/OptixCache_<user>`, Windows `%LOCALAPPDATA%\NVIDIA\OptixCache` [D] |
| oneAPI | Precompiled for Arc; others compile | Linux `$XDG_CACHE_HOME/libsycl_cache`, Windows `%AppData%\libsycl_cache` [D] |
| Metal | Compiles | `~/.cache/cycles/kernels`, macOS 15.4+ (168 MB here) |

On Windows, the Cycles cache is `cache\kernels` in Blender's 5.3 user folder. Do not put the OptiX cache on a network share: NVIDIA calls that undefined behaviour.

## 5. Denoising and the CPU path

### 5.1 Denoiser

**Use OIDN `HIGH` everywhere.** Intel states the same image quality on all devices, and every SSIM result here used it.

| Choice | Quality | Use |
|---|---|---|
| OIDN on the GPU | Reference | Default |
| OIDN on the CPU | Same model. [M] CPU render and denoise reached SSIM 0.9960 | Automatic fallback, or when memory is short |
| `OPTIX` denoiser | A different model. **No test on our logos, stripes or hubs** | Only after an A/B on an RTX card reaches 0.995 and close crops match |
| `BALANCED`, `FAST` | Lower by design | Previews |

Global SSIM can hide a damaged logo. Compare native crops of silkscreen, hairline stripes and hubs as well.

### 5.2 CPU path

Terra, lean parts, 1920×1080, M2 with 7 threads [M]:

| Run | Wall time | Peak memory | SSIM |
|---|---:|---:|---:|
| **24 samples, no guiding** | **46.3 s** | 2.12 GB | 0.9956 |
| 24 samples, guiding | 65.1 s | 3.33 GB | 0.9955 |
| 32 samples, guiding | 88.1 s | 3.49 GB | 0.9958 |
| 40 samples, no guiding | 67.4 s | 2.09 GB | 0.9960 |
| Metal, 64 samples | 31.6 s | 3.83 GB | 0.9963 |

- **Guiding stays off.** Large softboxes light these scenes directly, so there is little to learn. Test it again only for closed glass cases lit from inside.
- **Use 24 samples** for CPU photos. This rests on one scene, and the margin over 0.995 is thin.
- **Use lean parts.** They cut scene build from 4.3 to 2.3 s. With the state cap they scored SSIM 0.9959, against 0.9968 for the originals.
- **Do not pin cores.** Lower the priority instead, and leave one thread free on desktops. Pin only to split a server between jobs.

## 6. Browser path tracer

I ran `gpuProfile.ts` on 16 typical renderer strings. Software renderers, UHD, 780M, Arc 140V, RX 7900 XTX, RX 9070 XT and M2 come out right.

| Problem | Where | Fix |
|---|---|---|
| Arc A770 and B580 count as integrated: Chrome reports `Arc(TM) A770` | `gpuProfile.ts:260` | `/\barc(?:\(tm\))?\s+(?:pro\s+)?[ab](?:\d[1-8]0\|\d[05])\b/i`. This also keeps the B390 iGPU out |
| RX 6800M, 7600S and other mobile cards count as integrated | `:255` | `\brx\s*[4-9]\d{2,3}[ms]?\b` |
| RX Vega 56 and 64 count as integrated | `:252` | `/\bvega\s*(?!56\b\|64\b)\d{1,2}\b/i` |
| GT 1030 and MX cards get the settings of an RTX 4090 | `:248` | Start `\b(gt\|mx)\s?\d` at 1280 and 8×6 |
| A 1920-wide photo is split in two even on cards, 13% more pixels. The comment promises native FHD | `pathtracerSnapshot.ts:70` | Use one view when `width <= maxLongEdge`; same for rows |
| Smaller views do not reduce iGPU work. At 1280, a 4K photo needs 8 views and 27% more pixels | same | Limit output size or samples on iGPUs |

**Timeout protection** (`progressiveLoop.ts`)

1. While the shader compiles, `renderSample()` returns without drawing. The loop times these empty calls as about 1 ms and raises the batch to 6 tiles. The first real work is then unmeasured. **Wait until `tracer.isCompiling` is false, then reset the timing.**
2. The same wait counts toward the 120 s stall limit (`captureControl.ts:45`). Give compilation its own limit, since D3D11 shader builds can be slow [P].
3. Subdivision moves at most two steps, so 8×6 to 12×8 only halves a tile. Compute the grid from the measured time, aim for 100 ms a tile, and extend the ladder to 24×16.

| Platform | Graphics path | Start | Send to Cycles when |
|---|---|---|---|
| Mac, Apple Silicon | ANGLE Metal | 4×3 | A final photo is wanted |
| Windows, card | ANGLE D3D11 | 4×3 | The projected time exceeds 60 s |
| Windows, iGPU | ANGLE D3D11, 2 s limit | 12×8 | **By default** |
| Ubuntu, card | ANGLE on OpenGL or Vulkan, Mesa or NVIDIA | 4×3 | The projected time exceeds 60 s |
| Ubuntu, iGPU | Mesa | 8×6 | **By default** |
| `llvmpipe`, SwiftShader, WARP | CPU | Blocked already | Always |

Grid sizes and the 60 s limit are proposals [P]. After the first full sample, `sample time × samples × views` gives a real estimate; show it and offer the server. `powerPreference: 'high-performance'` is already set, but it is only a hint, so a laptop can still use its iGPU.

## 7. Portability fixes

### 7.1 `render_queue.py` and `render_worker.py`

| Line | Problem | Fix |
|---|---|---|
| `render_queue.py:12` | `import fcntl` fails on Windows | Use the `msvcrt.locking` branch from `hw_profile.py` |
| `render_worker.py:13` | `import resource` fails on Windows | Import inside `try`, use the function below |
| `render_worker.py:52` | `ru_maxrss` is bytes on macOS and KiB on Linux | Multiply by 1024 on Linux |
| `render_queue.py:29` | Mac-only Blender path | `BLENDER`, then `PATH`, then `%ProgramFiles%\Blender Foundation\Blender *\blender.exe` |
| `:43` | Windows returns 0, so the memory limit never triggers. Linux ignores video memory | Function below; add `nvidia-smi` or `mem_info_vram_used` |
| `:65-66` | States forced to 4M everywhere | Only on macOS |
| `:70`, `:110` | Process groups, `killpg` and `SIGKILL` do not exist on Windows | `CREATE_NEW_PROCESS_GROUP` and `taskkill /T /F /PID` |
| `:182` | Finds Blender's Python only on macOS, so development may run without its libraries | Search `5.*/python/bin/python*` beside the executable |
| `:31` | Misses AMD, Intel and Windows failures | Add `hipError`, `HIPRT`, `UR_RESULT_ERROR`, `device lost`, `launch timeout` |

Priority: `BELOW_NORMAL_PRIORITY_CLASS` in `creationflags` on Windows, `os.nice(5)` elsewhere. It affects the CPU only and does not protect the display from GPU work.

```python
def windows_memory(pid):  # not run on Windows yet
    import ctypes
    from ctypes import wintypes as w
    class Counters(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(n, ctypes.c_size_t) for n in
            ("peak_rss", "rss", "a", "b", "c", "d", "pagefile", "peak_pagefile", "private")]
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = w.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.POINTER(Counters), w.DWORD]
    k.CloseHandle.argtypes = [w.HANDLE]
    handle, info = k.OpenProcess(0x1000, False, pid), Counters(cb=ctypes.sizeof(Counters))
    if not handle:
        return 0
    ok = k.K32GetProcessMemoryInfo(handle, ctypes.byref(info), info.cb)
    k.CloseHandle(handle)
    return info.private if ok else 0
```

### 7.2 `cycles_device.py`

- **Driver check and single device:** use `choose()` from `opus56_device_pick.py`.
- **No lock:** `model_jobs.py` starts Blender without the GPU lock, so a backend render can overlap a queue job on this Mac. Share the lock.
- **Timeout:** 180 s is too short for slow CPUs. An i7-1165G7 is projected at about 150 s for one photo.

### 7.3 `hw_profile.py` as of 15:00

This is Astra's selector, and it was still changing. I called `solve()` with these devices:

| Input | Result | Expected |
|---|---|---|
| NVIDIA L4, Tesla T4 | CPU | `OPTIX` |
| GeForce MX450, Radeon PRO W7900 | CPU | `CUDA`, `HIP` |
| Radeon 8060S | CPU | `HIP` |
| "Intel(R) Graphics" (scores 453 [O]) | CPU | `ONEAPI`, if Cycles accepts it |
| Arc B390 | Treated as a card | iGPU |
| Radeon Pro 5500M on macOS | `METAL` | CPU |
| Radeon 780M | `HIP` | CPU is likely faster |
| RTX 4060 8 GB | `MAX` = 4M states | Unset |

It sets only `MAX`, so section 2.3 applies. Its 256 to 1024 tiles are not needed for timeouts.

## 8. Expected times

One Terra photo, lean parts, 1920×1080, 40 samples, in a warm worker.

`time = 2.3 s scene build + fixed cost + 15.8 s × 367 / score`

The fixed cost is 3.1 s on Apple, iGPUs and CPUs, and assumed to be 1.5 s on cards. The 15.8 s is the M2's fitted sampling time. Scores are Blender 5.2 medians, which have the most results.

**Check against measurements:** the formula gives 61.6 s for the M2's CPU, and Astra measured 65.7 s inside Blender. The GPU figure of 21.2 s, against 21.3 s measured (22.1 s wall), is no independent check: the formula was fitted on that GPU.

| Tier | Hardware | Score [O] | Seconds | Status |
|---|---|---:|---:|---|
| **A: under 8 s** | RTX 5090 / 4090 | 16,123 / 11,555 | 4 | [P] |
| | RX 7900 XTX / 9070 XT | 4,961 / 3,367 | 5-6 | [P] |
| | RTX 4060 / 5060, Arc B580, M4 Max 40-core | 2,969 / 3,687 / 2,842 / 5,867 | 5-6 | [P] |
| | RX 6800 XT, Arc A770, RTX 3060 / 2060 | 2,618 / 2,491 / 1,988 / 1,426 | 6-8 | [P] |
| | RX 9060 XT | 1,662 | 7 | [P] |
| **B: 8-20 s** | M5, Strix Halo 8060S, RX 7600 | 1,983 / 1,622 / 1,233 | 8-9 | [P] |
| | M4, Arc B390, RX 5700 XT, RX 6600, M3 | 1,274 / 1,271 / 963 / 807 / 956 | 10-12 | [P] |
| | GTX 1660 Super, Arc 140V 16 GB | 676 / 724 | 12-13 | [P] |
| | Ryzen 9 9950X, Core i9-14900K (CPU) | 666 / 524 | 14-16 | [P] |
| | Arc iGPU (Meteor Lake), GTX 1650 | 534 / 360 | 16-20 | [P] |
| **C: 20-45 s** | **M2 GPU, 10-core** | 367 | **21** | **[M]** |
| | GTX 1060, M1 GPU | 316 / 268 | 22-27 | [P] |
| | Ryzen AI 9 HX 370 CPU, or its 890M | 300 / 234 | 25, or 30 | [P] |
| | Ryzen 7 8845HS CPU, or its 780M | 232 / 184 | 30, or 37 | [P] |
| | Core i5-12400F, Ryzen 5 5600X (CPU) | 168 / 161 | 40-41 | [P] |
| **D: over 45 s** | **M2 CPU** | 103 | **66** | **[M]** |
| | Radeon 680M (one result) | 91 | 69 | [P] |
| | Ryzen desktop iGPU | 63 | 97 | [P] |
| | Core i7-1165G7 CPU, with Iris Xe | 40 | 150 | [P] |

**How far to trust this:**

- Expect ±50% on projected rows. Our Bevel and AO nodes trace extra rays, which Open Data scenes may not reflect.
- Laptop results vary with power limits, and several scores rest on few submissions: Arc 140V 16 GB has two.
- CPU rows assume 40 samples. The 24-sample setting took 31% less time on the M2.
- SSIM ≥ 0.995 is shown only on the M2, for two scenes. Other backends need one reference render each.

## 9. Tests still needed

One machine per row, Terra and T1 at 40 samples, compared with `base_*.png`:

1. **Windows with an RTX 4060-class card:** default states, then the OptiX denoiser A/B with close crops.
2. **Windows laptop with Arc graphics:** timeouts and memory on 16 GB.
3. **Ryzen 780M or 890M:** HIP against its own CPU. This decides finding 4.
4. **Ubuntu 24.04 with an RX 7000 card:** ROCm, HIP-RT and headless start.
5. **M3 or newer:** `metalrt` `AUTO` against `OFF`.

## 10. Notes on this audit

- I ran one Blender introspection script without rendering. It overlapped one of Astra's Metal runs, so `warmup.log` or `metal.log` may be slightly slow.
- I computed SSIM for the capped and lean-capped renders with the existing `compare_quality.py`, after the benchmarks had finished.

**Files:** `opus56_device_pick.py` (reference device choice), `opus56-states-check.py` (state count port).

**Sources:** [Cycles 5.3.1 source](https://github.com/blender/blender/tree/v5.3.1/intern/cycles), [Blender 5.3 GPU manual](https://docs.blender.org/manual/en/latest/render/cycles/gpu_rendering.html), [Blender Open Data](https://opendata.blender.org/), [OIDN 2.5](https://github.com/RenderKit/oidn/tree/v2.5.0), [ROCm requirements](https://rocm.docs.amd.com/projects/install-on-linux/en/latest/reference/system-requirements.html), [ROCm permissions](https://rocm.docs.amd.com/projects/install-on-linux/en/latest/install/prerequisites.html), [OptiX cache](https://github.com/NVIDIA/optix-dev/blob/main/include/optix_host.h), [NVIDIA persistence daemon](https://docs.nvidia.com/deploy/driver-persistence/persistence-daemon.html), [SYCL variables](https://github.com/intel/llvm/blob/sycl/sycl/doc/EnvironmentVariables.md), [Windows TDR](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/tdr-registry-keys).
