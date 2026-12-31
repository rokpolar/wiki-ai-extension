# SFFWiki Build Studio performance on Apple M2

Use **40 spp, threshold .045, minimum 6** for throughput at these two framings. Use **fast-photo at 64 spp** for extra margin on bright edges. Across the four tested sample budgets each increase in wall time bought higher SSIM, with diminishing returns. This is an empirical frontier for these frames. Each point was measured once, with no isolated shader or garbage-collection ablation.

Blender 5.3.1, 10-core Metal GPU, 16 GB unified memory. Runs were serial. Terra is 1920×1080, T1 is 1700×956. Fresh original baselines used 224 and 192 samples respectively. Terra's fresh baseline also scored 0.99992 SSIM against terra_jade_hero_1080p.png.

**Reading the tables.** Wall is process real time from /usr/bin/time -l including startup and teardown. Prep runs from script initialization to render start and includes perforation work. Original development and prep are inferred from rounded rig times. Original T1 punching is estimated from adjacent log timestamps. Terra had no punched sheets. RSS and footprint are decimal MB. Fresh processes may reuse system shader and filesystem caches.

- **empty** and **speed** use 40 spp. T1 empty and fast-photo populate fresh disk caches. Other optimized T1 rows read existing cache entries. Terra speed starts a fresh process without geometry cache hits.
- **batch** reports incremental wall time from first development completion through second development, including view setup. CPU and memory figures cover the whole pair. The two-shot processes took 45.23 s on Terra and 29.20 s on T1, averaging 22.62 and 14.60 s per image. First shots used different angles. Second shots match the benchmark cameras.
- Native crops show comparable walnut grain, STRIX lettering, hub reflections and perforation edges. Amplification reveals differences around the orange fan, bright vent rims and fine shadow texture. No obvious broad flattening or new shadow bands were visible. Tiny copper fins are partly obscured and defocused in this view, so these images cannot establish close-up parity.

### Terra

|Run|Wall s|User/sys s|Prep / perf3d s|Render s|Develop s|RSS MB|Footprint MB|Faces|PSNR dB|SSIM|Mean / p95 / p99|Speedup|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|base|119.33|11.25/3.13|5.8 / —|110.2|1.200|1988.3|8542.4|1,166,134|—|1.00000|0 / 0 / 0|1.00×|
|studio-photo|52.77|9.37/1.61|4.2 / 0.004|46.8|0.836|1977.3|7814.1|1,166,134|48.92|0.99766|0.32 / 1.33 / 3.67|2.26×|
|fast-photo|38.59|9.64/2.14|5.0 / 0.005|29.6|0.843|1932.3|7829.4|1,166,134|47.93|0.99726|0.36 / 1.33 / 4.00|3.09×|
|speed|25.76|9.15/1.92|4.3 / 0.004|19.3|0.875|1950.2|7790.0|1,166,134|47.00|0.99682|0.41 / 1.67 / 4.67|4.63×|
|preview|21.04|9.54/1.71|4.6 / 0.004|14.7|0.877|1945.2|7797.8|1,166,134|46.54|0.99649|0.45 / 1.67 / 5.00|5.67×|
|batch|19.9|12.61/2.74|1.0 / shared|17.9|1.069|1977.0|8085.1|1,166,134|47.00|0.99682|0.41 / 1.67 / 4.67|6.00×|

### T1

|Run|Wall s|User/sys s|Prep / perf3d s|Render s|Develop s|RSS MB|Footprint MB|Faces|PSNR dB|SSIM|Mean / p95 / p99|Speedup|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|base|59.24|14.37/2.67|6.6 / ~2.9|50.1|1.000|2829.4|8746.8|3,287,420|—|1.00000|0 / 0 / 0|1.00×|
|studio-photo|31.46|7.85/1.29|3.3 / 0.221|26.7|0.661|1854.3|7411.7|1,181,176|46.52|0.99729|0.43 / 2.00 / 5.00|1.88×|
|fast-photo|23.64|8.35/1.79|4.0 / 0.814|17.8|0.675|1834.3|7424.2|1,181,176|45.54|0.99662|0.48 / 2.33 / 5.67|2.51×|
|empty|17.54|8.83/1.77|4.4 / 0.892|11.5|0.672|1849.4|7424.0|1,181,176|44.57|0.99583|0.55 / 2.67 / 6.33|3.38×|
|speed|17.08|8.30/1.69|3.9 / 0.246|11.6|0.658|1860.7|7409.7|1,181,176|44.57|0.99583|0.55 / 2.67 / 6.33|3.47×|
|preview|14.71|8.11/1.65|3.4 / 0.232|9.6|0.815|1838.2|7400.6|1,181,176|44.13|0.99546|0.57 / 2.67 / 6.67|4.03×|
|batch|12.9|10.84/2.10|0.9 / shared|11.3|0.730|1891.9|7592.3|1,181,176|44.57|0.99583|0.55 / 2.67 / 6.33|4.59×|

## What changed and where to check

- Camera-ray factor multiplies bevel radius and AO distance. Zero disables useful secondary queries. Node evaluation itself may still cost time. No per-ray profiler was used. Samples drop from 6/4 to 3/2. The original already disables caustics and requests GPU OIDN with RGB, albedo, normal and accurate prefilter.
- Opaque builds use 6 total, 3 diffuse and 3 glossy bounces. Transmission and unused volume bounces are zero. Transparent depth is 12 with alpha textures or unpunched mode and 4 otherwise. Linked transmission, glass, refraction and node groups conservatively retain the original bounce budget. Blender’s installed Cycles properties define auto_scrambling_distance. The fast presets set it when exposed.
- Static repeated GLBs share mesh and material data through object copies. Terra linked the second RAM module. Editing a punched mesh first detaches shared data. Per-instance material edits require separate data. The face count follows the original RIG_REPORT convention and includes repeated instances.
- Flat views retain alpha on thin textured panels within 8 mm of the table. This skipped the 14,729-hole T1 ITX sheet. Remaining sheets preserve 931 + 931 + 180 holes. This is a pose and height heuristic, not an occlusion proof. Rim simplification uses a 300 mm framing estimate and 0.08 px tolerance for small holes, with an eight-point floor. No individual rim reduction is claimed for these scenes. For unusual framing use full geometry. Cache files store compressed geometry arrays keyed by GLB SHA-256, object, material, slot, geometry version and detail scale. Cache hits still reconstruct Blender mesh data.
- Only batches retain Cycles persistent data. Import, materials and punching happen once per batch. Camera and lights rebuild per shot. Temporary half-float EXR is deleted after development. Disk writes still occur. Float32 processing, broadcast coordinates, streaming blur accumulation and reused RGBA storage reduce temporary arrays. Collection runs after each shot. RSS and macOS peak footprint include the whole process. Neither measures dedicated VRAM on the M2.
- Inspect opt_compare_terra.png and opt_compare_t1.png for the 64-sample runs and speed_compare_*.png for 40 samples. Columns show baseline, candidate and 8× absolute difference. Rows show half-size overview and two native-resolution strips. Detail sheets pair baseline left and candidate right. Metrics use final 8-bit sRGB PNGs, per-channel PSNR, per-pixel average absolute RGB error in code values and sliding 11×11 uniform-window SSIM on Rec.709-weighted encoded luma with standard 0.01/0.03 constants. Only matching views have baselines.

## Run from outputs/photoreal-study

Use one Blender process at a time. The tested shell wrapper `bash opt/run NAME ...` selects Terra when NAME ends in terra and T1 otherwise. The prefix base selects the untouched rig. Use fresh names to keep the recorded runs.

```bash
B=/Applications/Blender.app/Contents/MacOS/Blender
rig=opt/cycles_studio_rig_fast.py
/usr/bin/time -l "$B" -b -t 0 --factory-startup --python-exit-code 1 -P "$rig" -- \
  --assembly assemblies/terra-jade-copper.json --view hero-34 --azimuth -40 \
  --elevation 17 --lens 58 --fstop 7.1 --fill 0.80 --tint neutral --exposure 0.25 \
  --led 0 --size 1920x1080 --device auto --preset fast-photo --cache-dir opt/cache \
  --out opt/example_terra.png
/usr/bin/time -l "$B" -b -t 0 --factory-startup --python-exit-code 1 -P "$rig" -- \
  --assembly assemblies/t1-reference.json --view flat-open-studio --tint reference \
  --quality standard --device auto --preset fast-photo --samples 40 --threshold .045 \
  --min-samples 6 --cache-dir opt/cache --out opt/example_t1.png
bash opt/run example_batch_terra --azimuths=-30,-40 --preset fast-photo --samples 40 --threshold .045 --min-samples 6 --cache-dir opt/cache
bash opt/run example_batch_t1 --azimuths=-34,-21.3 --preset fast-photo --samples 40 --threshold .045 --min-samples 6 --cache-dir opt/cache
bash opt/compare opt/base_terra.png opt/fast-photo_terra.png opt/example_compare.png
```

|Preset|Max spp|Threshold|Minimum|Use|
|---|---:|---:|---:|---|
|preview|32|.060|4|Layout and iteration|
|fast-photo|64|.035|8|Default for delivery|
|studio-photo|112|.025|16|Extra sampling for reflective detail|
|ultra|224|.020|32|Original shader sample counts, geometry and bounce budget. Untimed fallback|

The speed and batch rows use fast-photo with the three 40-sample overrides above. Quality controls resolution unless size is explicit. Add `--full-geometry` to preserve all perforations or `--save-exr` to retain HALF EXR. Multi-view runs share the first panel configuration. Use `--view flat-open-studio,flat-open-50` for separate camera presets or `--azimuths` for indexed shots of one view. Keep the camera JSON override off for angle sweeps.
