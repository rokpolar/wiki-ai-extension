# Why Build Studio renders look CG, and how to reach the reference photo

Scope: SFFWiki Build Studio (`prototypes/build-studio`), the offline scripts in `outputs/formd-t1`, and a new Cycles rig, `cycles_studio_rig.py`.
All code paths below are relative to `prototypes/build-studio/` unless stated. No tracked file was changed.

## 1. Summary

**Recommendation: Track C (hybrid).** Send the Studio assembly as a small manifest to a headless Cycles job for the final photo, and keep the browser for preview. The rig in this folder already renders our existing GLBs to photo-like quality, so the renderer is no longer the main risk. Asset detail is.

Causes in order of visible effect. Causes 5 and 6 were tested with an on/off comparison (`rig_test_ab_upgrades-off-on.png`). The order of 1-4 is my judgement from comparing renders:

| # | Cause | Evidence | Fix |
|---|---|---|---|
| 1 | No physical set: light from everywhere, no floor bounce, no dark areas to reflect | Offline scripts use a transparent film and a 0.72 world. The browser environment has a 0.64 ambient floor (`pathtracerShaders.ts:33`) | Real sweep, one dominant key, black flags (3.3, 5.4) |
| 2 | Wrong camera | Offline scripts are orthographic. The Studio has no flat-lay pose and no roll | Solved reference camera (3.4, 5.6) |
| 3 | Missing asset detail | No 11-13 blade fans with barrier rings, pinstripes, printed logos or brackets with screw holes | Hero-tier assets (section 6) |
| 4 | Fine detail lost by the browser denoiser and tone curve | The denoiser is guided only by normal and depth. three.js has no AgX look | OIDN in Cycles, or 5.5 and 5.7 |
| 5 | Flat perforations | Spec sections 3, 4 and 5.1 forbid real holes. T1 panels are 12-triangle boxes with an alpha mask | Punch real holes for the photo tier |
| 6 | No surface relief or edge response | Grain is assigned in `caseMaterials.ts:231-235`, but T1's case meshes have no UVs, so it samples one texel | Bevel and grain nodes, or 5.1 and 5.2 |

**What the comparison showed.** With the same set, camera and grade, turning off causes 5 and 6 still leaves a photographic image at full-product distance. The difference shows mainly up close: lit hole walls, softer edge highlights and less paper glare through the mesh. So fix light and camera first. Holes and surface relief are finishing work.

Two assumptions in the brief did not hold when measured:

- **The reference was shot at about 26 mm, not 40-50 mm.** I solved the camera from six T1 corners. The best fit is 25.9 mm equivalent with 1.6 px RMS error. A fixed 40 mm leaves 8.3 px, and 50 mm leaves 11.2 px. With 3 px of simulated picking error, the 5-95% range is 24.7-27.4 mm. The camera is about 43 cm away, 61.6° above the table, yawed 21.3° and rolled 4.9°.
- **The tint is strongly blue-violet, not slightly cool.** White paper reads sRGB (205, 214, 254) at top left and (176, 177, 229) at bottom right.

## 2. What the reference shows

| Feature | Measured or observed |
|---|---|
| Pose | Case lies flat with the GPU fans up and the side panel removed. The perforated lid faces the camera |
| Paper falloff | About 1.6:1 in linear light, from top left to bottom right |
| Key light | Large and soft, from the left and behind. The shadow falls to the lower right |
| Black plastics | sRGB 12-23 / 15-25 / 28-47. Never pure black, never grey |
| Lavender | Lit rim (169, 153, 242), shaded lid (102-114, 91-103, 184-204) |
| Reflections | Nothing bright sits in the camera's mirror direction, so flat black tops stay dark |
| GPU | Three fans with roughly 11-13 swept blades and a barrier ring, spun-metal hubs, thin silver pinstripes, tone-on-tone "GEFORCE RTX" print |
| Interior | Black struts and brackets with empty screw holes, cables packed at the front, printed radiator logo |

## 3. Audit by axis

### 3.1 Micro-geometry and physical accuracy

| Reference | Current state | Why it reads as CG | Fix |
|---|---|---|---|
| Hole walls catch light on one side and go dark on the other | Alpha mask with `alphaTest` 0.25 or 0.48, double-sided (`caseMaterials.ts:123-143`). T1's texture paints a dark rim instead (`outputs/formd-t1/build.py:35-37`) | The rim is the same from every angle and does not react to light. Thin alpha also creates moiré | Real bores with a small deburred edge, or the ray-cast hole shader for preview (5.3) |
| Sheet metal has visible thickness | Panels are boxes, but the holes do not show that depth | Panels look like printed film | Store sheet thickness in metadata and use it for the bores |
| 11-13 blades with a barrier ring | MSI has 7-ish broad blades and no ring. There is no ASUS PRIME asset | Silhouette and shadow rhythm differ | New fan asset: 11-13 blades, twist from root to tip, 0.6-1.0 mm trailing edge, ring |
| Fin stack visible between blades | Present on some cards, missing or simplified on others | Gaps between blades show a void | Fins at 1.4-2.0 mm pitch, 0.3-0.4 mm thick, 3-8 mm behind the rotor |
| Matte shroud with glossy inlays and pinstripes | Mostly one material per shroud | No contrast in gloss | Split into matte, satin and print materials, with 0.2-0.4 mm grooves |
| Recessed screws and empty holes | Hex drives are thin discs placed on the head (`build.py:89`) | No shadow inside the socket | Model a socket at least 1 mm deep |
| Cables fill the front chamber | The offline renders I reviewed show few or none there | The empty interior looks like a CAD view | Route bundles from PSU to GPU and board. The rig adds bundles from the manifest |
| Slight wear and misalignment | Everything is perfectly aligned | Too clean | Cable jitter and roughness variation, not random part offsets |

The hole count from the rig is a useful check. For the A4-H2O it traced 1536, 2283 and 2283 holes from the alpha textures. Those are exactly the counts recorded from the manufacturer STEP file in `outputs/review84/h2o/NOTES.md`.

### 3.2 Materials and PBR maps

**The anodized grain currently does nothing on T1's case panels.** There are three separate faults:

1. T1's `SFF_Case_Primary` and rail meshes have no UVs, and neither do most part GLBs (NF-A12x25, MSI, ProArt and Atmos have none). The path tracer fills missing UVs with zeros (`GeometryPreparationUtils.js:88-92`).
2. With zero UVs, tangents are degenerate. I ran the library's own function on three assets, and **every** tangent on the UV-less meshes was invalid: 41,930 of 41,930 on one, 44,544 of 44,544 on another, and 269,623 of 269,623 on the third.
3. `three-gpu-pathtracer` 0.0.23 has no `bumpMap` and no anisotropy. Even with UVs, bump would show only in the raster view.

Other findings:

| Topic | Current | Recommended |
|---|---|---|
| Black anodizing | Forced to metalness 0.86, roughness 0.31 (`caseMaterials.ts:105-108`) | Metalness 0.35, IOR 1.62, roughness 0.36-0.60. Dyed oxide acts like a dielectric layer over metal |
| Coloured anodizing | Same values | Metalness 0.82, roughness at least 0.47. Blasting before dyeing gives broad highlights that keep the dye colour |
| Plastics | Metalness 0.035, roughness 0.62 | Metalness up to 0.05, IOR 1.53, roughness 0.40-0.70. Blades 0.33-0.52 with slight mould ripple |
| Hub medallions | Painted highlight or modelled wedges on some cards. The 5090 FE already renders a convincing spun hub in Cycles without changes | Metallic 1.0, anisotropic 0.82, tangent running around the spin axis. This gives a real "bow-tie" that moves with the light |
| Print | Same roughness as its base, or missing | Separate material, roughness 0.34-0.60, 0.05 mm above the surface |
| Black level | Spec raises black to `#14161a` | Keep it for preview. For photos use linear albedo 0.016-0.022 |
| Edges | 1-2 bevel segments, often none | 0.2-0.35 mm radius, through a Bevel node when the mesh has none |

**Tone mapping.** Blender and three.js both use AgX, but three.js has no "look" option. On 24 test colours, stock three.js differed from Blender's *High Contrast* look by a mean of 14.9/255 (maximum 30.5). With the change in 5.5 the mean drops to 6.0 (maximum 14.4). That is close to the unavoidable base difference of 7.2, so the code comment "AgX matches Blender" is only approximately true.

AgX also bleaches bright saturated colours, which is why lavender looks chalky. The rig corrects this with a small saturation gain in linear light before AgX.

### 3.3 Lighting, sweep and optical physics

| Reference | Browser path tracer | Offline scripts |
|---|---|---|
| Paper bounces light into the case | White-studio has a sweep, but its bounce competes with strong ambient light | `film_transparent=True`: no floor, no bounce, black void |
| One dominant soft key | Key 0.92 × 1.18 m at 6.4, overhead 0.85, strip 8, plus painted softboxes in a 512 × 256 environment | Three lights of 3-4.2 W and a uniform 0.72 world |
| Blacks shaped by dark cards | Fill panel is there to "illuminate dark interior hardware" | None |
| Contact shadow from real occlusion | Correct in path tracing. The raster view uses a blurred blob and a 14 mm AO radius | None |

The `liftPaper` step multiplies bright paper by up to 1.414 after rendering (`pathtracerShaders.ts:351-352`). It brightens the paper but not the light the paper reflects, so the product looks cut out. Expose for the paper instead.

**Light set used by the rig.** Azimuth is relative to the camera. Distance and size are multiples of the subject's radius, so it scales to any part.

| Overhead set | Azimuth | Elevation | Distance | Size | Relative irradiance |
|---|---|---|---|---|---|
| Key softbox | -118° | 46° | 5.4 | 3.2 × 2.8 | 1.00 |
| Overhead bank | 10° | 80° | 5.0 | 4.0 × 2.6 | 0.34 |
| Cool fill | -40° | 30° | 6.4 | 4.0 × 2.4 | 0.16 |
| Edge strip | 112° | 26° | 4.8 | 0.5 × 3.4 | 0.10 |
| Black flag | 180° | 62° | 3.4 | 3.4 × 2.6 | absorbs |
| Black flag | 72° | 18° | 3.4 | 2.4 × 1.8 | absorbs |

- The first flag matters most. It sits where a flat top would mirror the ceiling into the camera. Without it, black shrouds turned grey in my tests.
- Lamp power is `irradiance × 10 × π × distance²`, so moving a light does not change exposure.
- The upright "hero" set also uses light linking: the edge strip lights only the product, and a backdrop wash lights only the paper.

### 3.4 Camera and post

| Topic | Current | Recommended |
|---|---|---|
| Projection | Offline scripts are orthographic. The Studio is perspective, 50 mm by default | Perspective everywhere |
| Pose and roll | Case is always upright, and `lookAt` removes any roll | Add a flat-lay pose and roll (5.6) |
| Focal length | One convention: 24 mm sensor *height* (`presets.ts:284`) | **26 mm in the photo equals 30.8 mm in the Studio at 16:9.** Convert before comparing |
| Depth of field | Correct: `focal / 8` gives an f/8 aperture | Keep it. At this distance f/8 is subtle, as in the photo |
| Bloom, vignette, grain | Applied to 8-bit pixels after AgX (`snapshotPostProcess.ts`) | Apply in linear float before AgX |
| Lens softness | None | 28% blend of a 0.8 px blur at 1700 px, up to 0.45 px of colour fringing at the corners |
| Halation | Threshold bloom | No threshold: 2% at 0.8% of width and 1% at 3.5% of width |
| Noise | Uniform | Grows with the square root of the signal, plus a small floor |

**Denoising.** The A-Trous filter works on final colour with a normal-and-depth guide. A silkscreen logo has the same normal and depth as its background, so only the colour weight protects it, and that weight must also be loose enough to remove noise. At 48 samples these conflict. OIDN with clean albedo and normal guides avoids the problem, and is what the rig uses.

### 3.5 Pipeline

**Track A: better browser rendering.**

| Bottleneck | Where |
|---|---|
| 4 bounces on desktop, 2 on mobile | `tracerLifecycle.ts:135` |
| 48 samples by default, 24 on mobile | `pathtracerSnapshot.ts:71` |
| All textures resized to 1024² | `tracerLifecycle.ts:146` |
| No bump, no anisotropy, no Bevel node | `three-gpu-pathtracer` 0.0.23 |
| No albedo guide for denoising | `pathtracer/denoise.ts` |
| Real holes are expensive to load and trace on visitor hardware | T1 alone has about 16,600 holes per set of panels |

Realistic ceiling: a good "studio preview", clearly better than today. It will not match the photo on hubs, hole walls or fine print, and results depend on the visitor's GPU. I also found that the lockfile pins `three-mesh-bvh` 0.10.1 while 0.8.3 is installed, so check which version the path tracer is really tested with.

**Track B: headless Cycles.** Gives every effect in this document from existing GLBs. It needs a render host, a queue and licence-safe assets. The repository already has most of this: `backend/app/cycles_device.py`, `render_model.py`, `render_glb_preview.py` and the preview job queue.

**Track C: hybrid (recommended).**

| | A: browser | B: Cycles only | C: hybrid |
|---|---|---|---|
| Matches the reference | Partly | Yes, limited by assets | Yes, limited by assets |
| Interactive | Yes | No | Yes |
| Server cost | None | Every image | Only final photos |
| Works on weak devices | Poorly | Yes | Yes |
| New work | Shader and denoiser changes | Export, job, UI | Export, job, UI, plus cheap preview fixes |

## 4. The rig: `cycles_studio_rig.py`

```sh
BLENDER=/Applications/Blender.app/Contents/MacOS/Blender
cd outputs/photoreal-study

# The reference setup, from a manifest
$BLENDER --background --factory-startup --python cycles_studio_rig.py -- \
  --assembly assemblies/t1-reference.json --view flat-open-studio --tint reference --out photo.png

# Any GLB
$BLENDER --background --factory-startup --python cycles_studio_rig.py -- \
  ../../prototypes/build-studio/public/models/T1.glb --view hero-34 --out t1.png

# Change exposure or tint without rendering again
$BLENDER --background --factory-startup --python cycles_studio_rig.py -- \
  --regrade photo.exr --tint cool --exposure 0.2 --out photo-cool.png
```

What it does, in order: import and mount parts on `socket_*` empties, open panels, set the pose, add cables, punch real perforations, upgrade materials, build the sweep and lights, render to linear EXR, then develop to PNG through AgX.

| Setting | Value |
|---|---|
| Samples, noise threshold, longest edge | draft 48 / 0.06 / 960, standard 192 / 0.02 / 1700, final 512 / 0.008 / 2560 |
| Bounces | 10 total, 5 diffuse, 5 glossy, 8 transmission, 24 transparent |
| Denoiser | OIDN, high quality, albedo + normal, accurate prefilter |
| Clamp, glossy filter | Indirect 8.0, filter glossy 0.6 |
| Tone mapping | AgX, High Contrast look |

Material recipe per class:

| Class | Bevel mm | Grain size mm, height µm | Roughness range | Albedo floor |
|---|---|---|---|---|
| Anodized | 0.30 | 0.18, 5.0 | 0.36-0.60 | 0.022 |
| Powder coat | 0.35 | 0.45, 7.0 plus 2.6 mm orange peel | 0.42-0.75 | 0.020 |
| Plastic | 0.22 | 0.34, 6.0 | 0.40-0.70 | 0.016 |
| Fan blade | 0.15 | 0.22, 1.6 plus 9 mm ripple | 0.33-0.52 | 0.016 |
| Bare metal | 0.10 | 0.30, 1.0 | 0.18-0.42 | none |
| Fins | none | none | 0.26-0.46 | 0.018 |
| Hub | 0.12 | radial grooves, 0.16 mm | 0.20-0.34 | 0.030 |
| Print | none | none | 0.34-0.60 | none |

Node graph (Blender 5.3):

```text
Authored normal -> Bevel (radius) -> Bump (orange peel) -> Bump (grain) -> Principled.Normal
Authored roughness + (Noise 38/m - 0.5) * smudge -> Clamp (class range)  -> Principled.Roughness
Authored colour -> Lighten (albedo floor) -> Multiply (AO 2.2 mm * 0.35) -> Principled.Base Color
Hub: normalize(cross(spin axis, position - spin centre))                  -> Principled.Tangent
```

## 5. Copy-paste changes for the browser

Status of each snippet:

| Snippet | Checked how |
|---|---|
| 5.1 Box UVs | **Run** on three real GLBs with the path tracer's own tangent function |
| 5.3 Hole shader | Hole maths **checked** against brute-force ray marching (20,000 rays, all agree). GLSL **not compiled** |
| 5.5 AgX look | Maths **compared** with Blender output. Insertion point confirmed in three r176. GLSL **not compiled** |
| 5.2, 5.4, 5.6, 5.7 | **Not run** |

Browsers could not start in this session (see 8.4), so test all of these in the Studio before merging.

### 5.1 Generate UVs in metres for meshes that have none

Call it on case and part meshes before `applyCaseFinish` and before `tracer.setScene`.

```ts
export function addBoxUVs(source: THREE.BufferGeometry, matrixWorld: THREE.Matrix4) {
  if (source.attributes.uv) return source;
  const g = source.index ? source.toNonIndexed() : source.clone();
  const p = g.attributes.position, uv = new Float32Array(p.count * 2);
  const v = [0, 1, 2].map(() => new THREE.Vector3());
  const n = new THREE.Vector3(), e = new THREE.Vector3();
  for (let i = 0; i < p.count; i += 3) {
    v.forEach((c, k) => c.fromBufferAttribute(p, i + k).applyMatrix4(matrixWorld));
    n.subVectors(v[1], v[0]).cross(e.subVectors(v[2], v[0]));
    const x = Math.abs(n.x), y = Math.abs(n.y), z = Math.abs(n.z);
    const [a, b] = x >= y && x >= z ? ['z', 'y'] as const : y >= z ? ['x', 'z'] as const : ['x', 'y'] as const;
    v.forEach((c, k) => { uv[(i + k) * 2] = c[a]; uv[(i + k) * 2 + 1] = c[b]; });
  }
  g.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  return g;
}
```

Result: invalid tangents fell from 100% to 0.01-4.9%, in 21-145 ms per model. The vertex count grows 3.2 to 5.3 times, so run `mergeVertices` afterwards or do this once at asset build time.

### 5.2 Use a normal map instead of a bump map

UVs are now in metres, so `repeat` is tiles per metre.

```ts
export function heightToNormal(h: Float32Array, size: number, metresPerTile: number, heightM: number) {
  const out = new Uint8Array(size * size * 4), k = (heightM * size) / (2 * metresPerTile);
  const at = (x: number, y: number) => h[((y + size) % size) * size + ((x + size) % size)];
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const nx = (at(x - 1, y) - at(x + 1, y)) * k, ny = (at(x, y - 1) - at(x, y + 1)) * k;
    const l = 1 / Math.hypot(nx, ny, 1), i = (y * size + x) * 4;
    out.set([(nx * l * .5 + .5) * 255, (ny * l * .5 + .5) * 255, (l * .5 + .5) * 255, 255], i);
  }
  const t = new THREE.DataTexture(out, size, size);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.setScalar(1 / metresPerTile);
  t.generateMipmaps = true; t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter;
  t.needsUpdate = true;
  return t;
}
```

```diff
 // caseMaterials.ts:231
-material.roughnessMap = grain.roughnessMap;
-material.bumpMap = grain.bumpMap;
-material.bumpScale = entry.role === 'rail' ? 0.00006 : 0.00008;
+material.roughnessMap = grain.roughnessMap;   // set its repeat to 1 / metresPerTile too
+material.normalMap = grain.normalMap;         // 0.046 m tile, 512 px, 5e-6 m height, blurred to about 0.18 mm
```

### 5.3 Perforations with visible thickness (raster preview only)

It casts the view ray through a hexagonal lattice of round holes and shades the wall it hits. Use it on a solid panel surface. The path tracer ignores `onBeforeCompile`, so the photo tier needs real holes.

```ts
export function thickPerforation(material: THREE.MeshStandardMaterial,
  { pitch, radius, thickness }: { pitch: number; radius: number; thickness: number }) {
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uPerf = { value: new THREE.Vector3(pitch, radius, thickness) };
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
        varying vec3 vPerfPos; varying vec3 vPerfNormal; varying vec3 vPerfEye;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        vPerfPos = position; vPerfNormal = normal;
        vPerfEye = ( inverse( modelMatrix ) * vec4( cameraPosition, 1.0 ) ).xyz;`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
        varying vec3 vPerfPos; varying vec3 vPerfNormal; varying vec3 vPerfEye;
        uniform vec3 uPerf; // pitch, radius, thickness in object units
        vec2 perfCentre( vec2 p ) {
          vec2 s = vec2( uPerf.x, uPerf.x * 1.7320508 );
          vec2 a = s * floor( p / s + 0.5 ), b = s * ( floor( p / s ) + 0.5 );
          return distance( p, a ) < distance( p, b ) ? a : b;
        }`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        {
          vec3 n = normalize( vPerfNormal );
          vec3 u = normalize( abs( n.y ) > 0.9 ? cross( vec3( 1, 0, 0 ), n ) : cross( vec3( 0, 1, 0 ), n ) );
          vec3 v = cross( n, u );
          vec2 p = vec2( dot( vPerfPos, u ), dot( vPerfPos, v ) ), d = p - perfCentre( p );
          float r2 = uPerf.y * uPerf.y;
          if ( dot( d, d ) < r2 ) {
            vec3 ray = normalize( vPerfPos - vPerfEye );
            vec2 slope = vec2( dot( ray, u ), dot( ray, v ) ) / max( abs( dot( ray, n ) ), 1e-3 );
            vec2 e = d + slope * uPerf.z;
            if ( dot( e, e ) < r2 ) discard;               // straight through the sheet
            float a = dot( slope, slope ), b = dot( d, slope ), c = dot( d, d ) - r2;
            float depth = ( - b + sqrt( max( b * b - a * c, 0.0 ) ) ) / max( a, 1e-8 );
            vec2 w = - ( d + slope * depth ) / uPerf.y;    // the wall faces the hole's axis
            normal = normalize( normalMatrix * ( u * w.x + v * w.y ) );
            diffuseColor.rgb *= mix( 0.75, 0.30, clamp( depth / uPerf.z, 0.0, 1.0 ) );
          }
        }`);
  };
  return material;
}
```

Limits: it assumes unquantized, uniformly scaled object units and does not anti-alias hole edges. Fade to the existing averaged coverage when a hole is smaller than about 3 px.

### 5.4 Negative fill in the path-tracer environment

```diff
 // pathtracerShaders.ts:33, inside generationCallback
-    const ambientGain = isDark ? 0.25 : 0.64;
-    color.multiplyScalar(ambientGain);
+    const ambientGain = isDark ? 0.25 : 0.28;
+    // Black flag opposite the key: dark parts need something dark to reflect.
+    const fromKey = Math.cos(polar.theta - keyAzimuth);
+    const flag = 1 - 0.85 * THREE.MathUtils.smoothstep(-fromKey, 0.25, 0.8);
+    color.multiplyScalar(ambientGain * flag);
```

Then reduce the overhead gain from 3.6 to about 1.6, remove `liftPaper`, and raise exposure until the paper reads about sRGB 215-225. Check that `polar.theta` and `keyAzimuth` share the same zero direction before tuning.

### 5.5 Match Blender's AgX High Contrast look

Run once, before the first material compiles. It affects everything using AgX, including the raster view.

```ts
const anchor = 'color = clamp( color, 0.0, 1.0 );\n\n\t// Apply sigmoid';
const look = `
	color = ( color - 0.60606 ) * 1.4 + 0.60606; // contrast around middle grey, in log space
	color = mix( vec3( dot( color, vec3( 0.2126, 0.7152, 0.0722 ) ) ), color, 0.95 );
	`;
const chunk = THREE.ShaderChunk.tonemapping_pars_fragment;
if (!chunk.includes(anchor)) throw new Error('AgX chunk changed: update the look patch');
THREE.ShaderChunk.tonemapping_pars_fragment = chunk.replace(anchor, look + anchor);
```

For *Medium High Contrast*, use 1.2 and skip the saturation line. The pivot is `log2(0.18)` expressed in three.js's log range.

### 5.6 Flat-lay pose and the reference camera

```ts
// Case on its +X side, GPU side up. Apply to the assembly group, then lower it onto the floor.
const flat = new THREE.Matrix4().makeBasis(
  new THREE.Vector3(0, -1, 0), new THREE.Vector3(0, 0, 1), new THREE.Vector3(-1, 0, 0));
assembly.quaternion.setFromRotationMatrix(flat);

const FLAT_OPEN_STUDIO = {
  direction: [-0.173, 0.880, 0.443], // azimuth -21.3 deg, elevation 61.6 deg
  baseDistance: 0.456,
  focalLengthMm: 30.8,               // Studio convention at 16:9 = 26 mm full-frame equivalent
  rollDeg: 4.9,
};
// in createPathtraceCamera, after ptCam.lookAt(target)
ptCam.rotateZ(THREE.MathUtils.degToRad(rollDeg));
```

### 5.7 Denoise lighting, not texture

Add a second G-buffer attachment holding linear base colour (with its map) and roughness. Divide by it before the first pass and multiply back in the last one.

```glsl
// first pass, when reading tColor
vec3 demod = texture2D(tAlbedo, uv).rgb + 0.04;   // 0.04 keeps black plastic stable
px.rgb /= demod;
// extra guide weight in the kernel, so matte and glossy areas do not mix
wGeo *= exp(-abs(cRough - sRough) / 0.08);
// final pass, before tone mapping
straightRgb *= texture2D(tAlbedo, vUv).rgb + 0.04;
```

Use the same `demod` in every pass, and skip it for sweep pixels, which have no G-buffer entry.

## 6. SFFWiki 3D Asset Spec v3 proposal

Keep the v2 preview tier as it is. Add an optional **hero tier** for photos, so visitors never download it.

| Topic | v2 | v3 hero tier |
|---|---|---|
| Perforations | Flat, alpha only, real holes forbidden | Preview unchanged. Panel metadata carries thickness, pitch, diameter and pattern, so the renderer can punch holes. Authored holes also allowed |
| UVs | Not required | Required on all visible meshes, in metres (1 UV unit = 1 m), except authored textures |
| Bevels | 1-2 segments | 0.2-0.5 mm on every visible edge, 2-3 segments |
| Fans | One rotor mesh | Correct blade count, twist, barrier ring if the product has one. Rotor is a separate node with its spin axis in metadata |
| Hubs | Painted texture | Flat geometry, material `SFF_Hub_Spun`, no painted highlight |
| Shroud | One material | `SFF_Plastic_Matte`, `SFF_Plastic_Satin`, `SFF_Print_*` |
| Print | Baked into base colour | Separate mesh or mask with its own roughness |
| Heatsink | Optional | Fins visible through every fan opening |
| Fasteners | Flat disc drives | Socket recess at least 1 mm deep |
| Cables | Not covered | `port_*` empties for GPU power, 24-pin, EPS and PSU outlets |
| Triangles | Case up to 500k, GPU up to 300k | Case up to 2M after punching, GPU up to 1M |

Panel metadata example:

```json
{ "perf": { "pattern": "hex", "pitchMm": 5.5, "diameterMm": 4.0, "thicknessMm": 1.5, "edgeBreakMm": 0.15 } }
```

Automatic checks to add to the validator: UV presence, blade count against the product sheet, hub material name, `perf` metadata on every `SFF_Perf_Mesh`, and a fixed rig render at `flat-open-studio` for human review.

## 7. Rollout

1. **Export a manifest, not a baked GLB.** Send model IDs, sockets, finishes, open panels and camera. The files in `assemblies/` are the working format, and `--camera` is designed to take the Studio's position, target and FOV. The server then resolves IDs to its own files, so clients never upload geometry or file paths.
2. **Add a `studio-photo` job** to the existing backend queue. Run one render at a time per GPU, with a timeout, and cache by manifest hash.
3. **Add a "Photo render" button** to the snapshot dialog, next to the existing path tracer.
4. **Ship the cheap preview fixes** in order of effect: 5.4 (light), 5.6 (pose and camera), 5.5 (tone), then 5.7, 5.1 with 5.2, and 5.3. Compare before and after on the same camera.
5. **Build one hero asset end to end**: an 11-13 blade, three-fan GPU. It closes the biggest remaining gap to the reference.

## 8. Test results and limits

### 8.1 Final renders

All are 1700 × 956 at 128 samples with OIDN, on the CPU with 6 threads at low priority. Another Blender job was running during the first three, so treat the times as upper bounds.

| File | Build | Render time | Verdict |
|---|---|---|---|
| `rig_test_flat-open_t1-lavender.png` | T1 lavender/white, B850-I, MSI RTX 5080, SF1000, Atmos 240 | 243 s | Matches the reference in camera, light, falloff and tone. GPU, frame colour and logos differ |
| `rig_test_t1-5090fe_flat-open-studio.png` | T1 silver, B850-I, RTX 5090 FE, SF1000, 2 × NF-A12x25 | 365 s | Reads as a product photo |
| `rig_test_t1-5090fe_close-up.png` | Same build, 85 mm | 254 s | Best result: hole walls, spun hub, natural blur |
| `rig_test_hero-34_a4-h2o.png` | A4-H2O closed | 145 s | Clean and grounded. The top rear edge nearly merges with the backdrop |
| `rig_test_hero-34_t1-black.png` | T1 black, closed | 197 s | Clean. Black panels keep their edges |
| `rig_test_vs_reference.png` | Photo on the left, rig on the right | - | Comparison sheet |
| `rig_test_ab_upgrades-off-on.png` | Holes and materials off on the left, on at right | - | 1100 × 620 drafts |

On the M2 GPU, the T1 reference build took **56 s to render and 72 s in total** at 1700 × 956 and 192 samples. That was measured earlier, before the crash described in 8.4.

### 8.2 Colour against the photo (sRGB)

| Patch | Photo | Rig |
|---|---|---|
| Paper, top left | 205, 214, 254 | 216, 219, 245 |
| Paper, bottom right | 176, 177, 229 | 175, 180, 220 |
| Lavender lid | 99, 88, 180 | 88, 71, 185 |
| Black shroud, lit part | 55, 63, 105 | 46, 53, 101 |

The product differs, so the lid and shroud patches are matched by eye, not by position.

### 8.3 What was tested

- **Working:** manifests, `--mount`, `.blend` input, several GLBs at once, `--camera`, `--save-blend`, `--regrade`, all six views, CPU fallback, and automatic retry after a real GPU out-of-memory failure.
- **Not tested:** cases with glass panels, `--led` with a visible LED, OptiX/CUDA/HIP devices, `--camera` compared pixel-for-pixel with a Studio view, and the `final` quality preset.
- **Known limits:** textured logos are only as sharp as the source asset. Cable bundles are generic curves, not routed around parts. The rear frame takes the lavender finish, while in the photo it is black.

### 8.4 GPU contention and the desktop crash

At 02:28 the macOS watchdog restarted WindowServer after it had been unresponsive for 81 seconds, which ended the desktop session. My Metal renders and a second Blender job were sharing the 16 GB M2 at the time, and my renders very likely contributed. After that, Metal and browsers could not start from this session, so I moved to CPU rendering.

For the production job this means:

- Run **one GPU render at a time per machine**. The rig takes a lock file, but other Blender scripts do not honour it.
- Do not render on a machine someone is using, unless on CPU at low priority.
- Do not trust Blender's exit code. It returned 0 after running out of GPU memory and saved a noisy image. The rig reads the log and retries.
