import * as THREE from 'three';

export interface SurfaceTextureSet {
  map: THREE.CanvasTexture;
  roughnessMap: THREE.CanvasTexture;
  bumpMap: THREE.CanvasTexture;
  bumpScale: number;
  dispose: () => void;
}

export interface AluminumGrainSet {
  roughnessMap: THREE.CanvasTexture;
  bumpMap: THREE.CanvasTexture;
  dispose: () => void;
}

/** Deterministic PRNG (Mulberry32) so studio textures look consistent across renders */
function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Smooth 2D tileable value noise */
function createTileableNoiseGrid(gridSize: number, seed: number): Float32Array {
  const rand = mulberry32(seed);
  const grid = new Float32Array(gridSize * gridSize);
  for (let i = 0; i < grid.length; i++) grid[i] = rand();
  return grid;
}

function sampleTileableNoise(
  grid: Float32Array,
  gridSize: number,
  u: number,
  v: number
): number {
  const x = ((u % 1) + 1) % 1 * gridSize;
  const y = ((v % 1) + 1) % 1 * gridSize;
  const x0 = Math.floor(x) % gridSize;
  const y0 = Math.floor(y) % gridSize;
  const x1 = (x0 + 1) % gridSize;
  const y1 = (y0 + 1) % gridSize;
  const fx = x - Math.floor(x);
  const fy = y - Math.floor(y);
  const sx = fx * fx * (3 - 2 * fx);
  const sy = fy * fy * (3 - 2 * fy);

  const n00 = grid[y0 * gridSize + x0];
  const n10 = grid[y0 * gridSize + x1];
  const n01 = grid[y1 * gridSize + x0];
  const n11 = grid[y1 * gridSize + x1];

  const nx0 = n00 + (n10 - n00) * sx;
  const nx1 = n01 + (n11 - n01) * sx;
  return nx0 + (nx1 - nx0) * sy;
}

function makeCanvasTexture(
  canvas: HTMLCanvasElement,
  repeat: number,
  srgb: boolean,
  anisotropy = 8
): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(repeat, repeat);
  tex.anisotropy = anisotropy;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Tileable micro bead-blasted 6061 CNC anodized aluminum roughness + bump maps.
 * Gives metallic surfaces realistic soft velvety sheen instead of flat plastic.
 */
export function createAnodizedAluminumGrain(anisotropy = 8): AluminumGrainSet {
  const size = 256;
  const rand = mulberry32(6061);
  const coarse = createTileableNoiseGrid(16, 6062);

  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = size;
  roughCanvas.height = size;
  const rCtx = roughCanvas.getContext('2d')!;
  const rImg = rCtx.createImageData(size, size);

  const bumpCanvas = document.createElement('canvas');
  bumpCanvas.width = size;
  bumpCanvas.height = size;
  const bCtx = bumpCanvas.getContext('2d')!;
  const bImg = bCtx.createImageData(size, size);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const idx = (y * size + x) * 4;
      const fine = rand();
      const blotch = sampleTileableNoise(coarse, 16, u, v);
      // Center around ~220 so base material roughness stays true while adding organic variation
      const roughVal = Math.max(175, Math.min(255, Math.round(212 + (fine - 0.5) * 34 + (blotch - 0.5) * 24)));
      const bumpVal = Math.max(0, Math.min(255, Math.round(128 + (fine - 0.5) * 90 + (blotch - 0.5) * 30)));

      rImg.data[idx] = roughVal;
      rImg.data[idx + 1] = roughVal;
      rImg.data[idx + 2] = roughVal;
      rImg.data[idx + 3] = 255;

      bImg.data[idx] = bumpVal;
      bImg.data[idx + 1] = bumpVal;
      bImg.data[idx + 2] = bumpVal;
      bImg.data[idx + 3] = 255;
    }
  }

  rCtx.putImageData(rImg, 0, 0);
  bCtx.putImageData(bImg, 0, 0);

  const roughnessMap = makeCanvasTexture(roughCanvas, 6, false, anisotropy);
  const bumpMap = makeCanvasTexture(bumpCanvas, 6, false, anisotropy);

  return {
    roughnessMap,
    bumpMap,
    dispose: () => {
      roughnessMap.dispose();
      bumpMap.dispose();
    },
  };
}

export type FloorMaterialStyle =
  | 'studio-paper'
  | 'black-slate'
  | 'walnut-desk'
  | 'woven-deskmat'
  | 'architectural-concrete';

/**
 * Generates high-detail procedural PBR surface textures (albedo + roughness + bump)
 * for each studio environment so snapshots look grounded on real physical materials.
 */
export function createFloorSurfaceTextures(
  style: FloorMaterialStyle,
  anisotropy = 8
): SurfaceTextureSet {
  const size = 512;
  const rand = mulberry32(
    style === 'studio-paper'
      ? 101
      : style === 'black-slate'
        ? 202
        : style === 'walnut-desk'
          ? 303
          : style === 'woven-deskmat'
            ? 404
            : 505
  );

  const nLow = createTileableNoiseGrid(12, 11 + style.length);
  const nMid = createTileableNoiseGrid(32, 37 + style.length);
  const nHigh = createTileableNoiseGrid(96, 73 + style.length);

  const colorCanvas = document.createElement('canvas');
  colorCanvas.width = size;
  colorCanvas.height = size;
  const cCtx = colorCanvas.getContext('2d')!;
  const cImg = cCtx.createImageData(size, size);

  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = size;
  roughCanvas.height = size;
  const rCtx = roughCanvas.getContext('2d')!;
  const rImg = rCtx.createImageData(size, size);

  const bumpCanvas = document.createElement('canvas');
  bumpCanvas.width = size;
  bumpCanvas.height = size;
  const bCtx = bumpCanvas.getContext('2d')!;
  const bImg = bCtx.createImageData(size, size);

  let repeat = 7;
  let bumpScale = 0.0012;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const idx = (y * size + x) * 4;
      const low = sampleTileableNoise(nLow, 12, u, v);
      const mid = sampleTileableNoise(nMid, 32, u, v);
      const high = sampleTileableNoise(nHigh, 96, u, v);
      const micro = rand();

      let r = 200;
      let g = 205;
      let b = 212;
      let rough = 200;
      let bump = 128;

      if (style === 'studio-paper') {
        repeat = 8;
        bumpScale = 0.0005;
        // Seamless studio matte paper sweep with ultra-fine fiber texture
        const fbm = low * 0.45 + mid * 0.35 + high * 0.2;
        const base = 218 + (fbm - 0.5) * 10 + (micro - 0.5) * 4;
        r = base;
        g = base + 2;
        b = base + 6;
        rough = 206 + (mid - 0.5) * 26 + (micro - 0.5) * 14;
        bump = 128 + (high - 0.5) * 32 + (micro - 0.5) * 18;
      } else if (style === 'black-slate') {
        repeat = 6;
        bumpScale = 0.0022;
        // Honed dark basalt/slate with subtle mineral strata & matte-satin variation (periodic in u & v)
        const warp = sampleTileableNoise(nLow, 12, u + low * 0.25, v + mid * 0.25);
        const strata = Math.sin((u * 3 + v * 2 + warp * 1.6) * Math.PI * 2) * 0.5 + 0.5;
        const vein = Math.pow(Math.abs(Math.sin((u * 2 - v * 2 + warp * 2.2) * Math.PI)), 18);
        const base = 22 + strata * 10 + mid * 8 + vein * 22 + (micro - 0.5) * 3;
        r = base;
        g = base + 2;
        b = base + 6;
        rough = 158 + (1 - strata) * 48 + high * 24 - vein * 22;
        bump = 115 + strata * 30 + high * 22 - vein * 38;
      } else if (style === 'walnut-desk') {
        repeat = 5;
        bumpScale = 0.0024;
        // Multi-plank oiled walnut desktop with wood rings, fine pores & plank seam
        const plankIdx = Math.floor(v * 4);
        const plankV = (v * 4) % 1;
        const seamDist = Math.min(plankV, 1 - plankV);
        const seamMask = seamDist < 0.012 ? seamDist / 0.012 : 1;
        const plankTint = ((plankIdx * 37) % 10) * 1.4 - 6;

        const grainShift = low * 0.14 + mid * 0.05;
        const ring = Math.sin((v * 28 + grainShift * 26 + Math.sin(u * Math.PI * 2) * 0.6) * Math.PI);
        const grain = ring * 0.5 + 0.5;
        const pore = high > 0.78 && micro > 0.55 ? 0.18 : 0;

        r = (118 + grain * 34 + plankTint) * (0.55 + 0.45 * seamMask) - pore * 42;
        g = (81 + grain * 24 + plankTint * 0.7) * (0.55 + 0.45 * seamMask) - pore * 32;
        b = (56 + grain * 16 + plankTint * 0.5) * (0.55 + 0.45 * seamMask) - pore * 22;

        // Satin oil finish: pores and seams are rougher, smooth wood grain catches soft light
        rough = 122 + (1 - grain) * 36 + pore * 85 + (1 - seamMask) * 90;
        bump = 132 + grain * 20 - pore * 80 - (1 - seamMask) * 95;
      } else if (style === 'woven-deskmat') {
        repeat = 14;
        bumpScale = 0.0018;
        // Micro-weave dark cordura / gaming deskmat texture
        const wx = Math.sin(u * Math.PI * 64) * 0.5 + 0.5;
        const wy = Math.sin(v * Math.PI * 64) * 0.5 + 0.5;
        const weave = ((Math.floor(u * 64) + Math.floor(v * 64)) % 2 === 0 ? wx : wy);
        const base = 20 + weave * 9 + (low - 0.5) * 6 + (micro - 0.5) * 3;
        r = base;
        g = base + 2;
        b = base + 7;
        rough = 185 + (1 - weave) * 38 + (mid - 0.5) * 18;
        bump = 100 + weave * 56 + (micro - 0.5) * 14;
      } else {
        // architectural-concrete
        repeat = 5;
        bumpScale = 0.0025;
        const fbm = low * 0.5 + mid * 0.3 + high * 0.2;
        const pit = high < 0.14 && micro < 0.35 ? 1 : 0;
        const base = 44 + (fbm - 0.5) * 26 - pit * 18 + (micro - 0.5) * 4;
        r = base;
        g = base + 3;
        b = base + 8;
        rough = 108 + (1 - fbm) * 62 + pit * 75 + (micro - 0.5) * 18;
        bump = 130 + (mid - 0.5) * 40 + (high - 0.5) * 30 - pit * 72;
      }

      cImg.data[idx] = Math.max(0, Math.min(255, Math.round(r)));
      cImg.data[idx + 1] = Math.max(0, Math.min(255, Math.round(g)));
      cImg.data[idx + 2] = Math.max(0, Math.min(255, Math.round(b)));
      cImg.data[idx + 3] = 255;

      const rv = Math.max(20, Math.min(255, Math.round(rough)));
      rImg.data[idx] = rv;
      rImg.data[idx + 1] = rv;
      rImg.data[idx + 2] = rv;
      rImg.data[idx + 3] = 255;

      const bv = Math.max(0, Math.min(255, Math.round(bump)));
      bImg.data[idx] = bv;
      bImg.data[idx + 1] = bv;
      bImg.data[idx + 2] = bv;
      bImg.data[idx + 3] = 255;
    }
  }

  cCtx.putImageData(cImg, 0, 0);
  rCtx.putImageData(rImg, 0, 0);
  bCtx.putImageData(bImg, 0, 0);

  const map = makeCanvasTexture(colorCanvas, repeat, true, anisotropy);
  const roughnessMap = makeCanvasTexture(roughCanvas, repeat, false, anisotropy);
  const bumpMap = makeCanvasTexture(bumpCanvas, repeat, false, anisotropy);

  return {
    map,
    roughnessMap,
    bumpMap,
    bumpScale,
    dispose: () => {
      map.dispose();
      roughnessMap.dispose();
      bumpMap.dispose();
    },
  };
}

// ---------------------------------------------------------------------------
// FormD T1 perforated mesh panels (alpha-tested holes + chamfer normal map)
// ---------------------------------------------------------------------------

export type PerforatedVariant = 'fine-hex' | 'coarse-round';

export interface PerforatedMeshTextureSet {
  alphaMap: THREE.CanvasTexture;
  normalMap: THREE.CanvasTexture;
  roughnessMap: THREE.CanvasTexture;
  dispose: () => void;
}

/**
 * Seamless 512x512 perforation maps that match T1.glb's millimetre-pitched UVs (1 tile = 1 UV unit):
 *  - 'coarse-round' (T1 Perf Top / Bottom): 48x48mm tile, 8x8 round holes centred on grid points (i/8, j/8),
 *    hole radius 2.38/6.0 = 0.3967 cell.
 *  - 'fine-hex' (T1 Perf Side): 36x36.4mm tile, 12 columns x 14 rows, even rows shifted +0.25 col and
 *    odd rows -0.25 col, hex circumradius 1.05mm (0.35 col / 0.404 row). Row centres are assumed at j/14.
 * All distances use periodic modulo cell arithmetic so the tile wraps across 0/1 without seams.
 * alpha: 1 = solid, 0 = hole (use with alphaTest ~0.48). Maps are linear (NoColorSpace).
 */
export function createPerforatedMeshTextures(
  variant: PerforatedVariant,
  anisotropy = 8
): PerforatedMeshTextureSet {
  const N = 512;
  const alphaData = new Uint8ClampedArray(N * N * 4);
  const normalData = new Uint8ClampedArray(N * N * 4);
  const roughData = new Uint8ClampedArray(N * N * 4);

  const round = variant === 'coarse-round';
  const cols = round ? 8 : 12;
  const rows = round ? 8 : 14;
  const HEX_COL_MM = 3.0;
  const HEX_ROW_MM = 2.6;
  const HEX_R_MM = 1.05;
  const HEX_APOTHEM = HEX_R_MM * Math.cos(Math.PI / 6);
  const ROUND_R = 2.38 / 6.0;
  // chamfer band width in the metric of the distance function (cell units for round, mm for hex)
  const bevel = round ? 0.075 : 0.28;
  const aa = round ? 1.0 / 64 : 0.5 / 14; // ~1px anti-alias width in the same metric

  /** signed distance to the nearest hole edge (<0 inside the hole) + outward direction in uv space */
  const sample = (u: number, v: number): { d: number; nx: number; ny: number } => {
    if (round) {
      const fu = u * cols;
      const fv = v * rows;
      const dx = fu - Math.round(fu);
      const dy = fv - Math.round(fv);
      const dist = Math.hypot(dx, dy);
      const inv = dist > 1e-6 ? 1 / dist : 0;
      return { d: dist - ROUND_R, nx: dx * inv, ny: dy * inv };
    }
    let best = Infinity;
    let bnx = 0;
    let bny = 0;
    const j0 = Math.round(v * rows);
    for (let dj = -1; dj <= 1; dj++) {
      const j = j0 + dj;
      const parity = ((j % rows) + rows) % rows % 2; // rows is even -> consistent across wrap
      const shift = parity === 0 ? 0.25 : -0.25;
      const fu = u * cols - shift;
      const dxCol = fu - Math.round(fu);
      const dyRow = v * rows - j;
      const px = dxCol * HEX_COL_MM;
      const py = dyRow * HEX_ROW_MM;
      // pointy-along-x hexagon: edge normals at 30, 90, 150 degrees
      let m = -Infinity;
      let mnx = 0;
      let mny = 0;
      for (let k = 0; k < 3; k++) {
        const a = Math.PI / 6 + (k * Math.PI) / 3;
        const ax = Math.cos(a);
        const ay = Math.sin(a);
        const proj = px * ax + py * ay;
        if (Math.abs(proj) > m) {
          m = Math.abs(proj);
          const sgn = proj >= 0 ? 1 : -1;
          mnx = ax * sgn;
          mny = ay * sgn;
        }
      }
      const d = m - HEX_APOTHEM;
      if (d < best) {
        best = d;
        // convert mm-space direction back to uv-proportional direction (tangent space is uv aligned)
        bnx = mnx;
        bny = mny;
      }
    }
    return { d: best, nx: bnx, ny: bny };
  };

  const smooth = (e0: number, e1: number, x: number): number => {
    const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0)));
    return t * t * (3 - 2 * t);
  };

  for (let py = 0; py < N; py++) {
    const v = 1 - (py + 0.5) / N; // canvas y is down, texture v is up (flipY)
    for (let px = 0; px < N; px++) {
      const u = (px + 0.5) / N;
      const { d, nx, ny } = sample(u, v);
      const idx = (py * N + px) * 4;

      const alpha = smooth(-aa, aa, d);
      const a8 = Math.round(alpha * 255);
      alphaData[idx] = a8;
      alphaData[idx + 1] = a8;
      alphaData[idx + 2] = a8;
      alphaData[idx + 3] = 255;

      // chamfer: surface height rises away from the hole edge across `bevel`
      let tx = 0;
      let ty = 0;
      let rough = 0.82;
      if (d >= 0 && d < bevel) {
        const falloff = 1 - smooth(bevel * 0.6, bevel, d);
        const slope = 0.85 * falloff;
        tx = -nx * slope;
        ty = -ny * slope;
        rough = 0.52 + 0.3 * (d / bevel);
      }
      const inv = 1 / Math.hypot(tx, ty, 1);
      normalData[idx] = Math.round((tx * inv * 0.5 + 0.5) * 255);
      normalData[idx + 1] = Math.round((ty * inv * 0.5 + 0.5) * 255);
      normalData[idx + 2] = Math.round((inv * 0.5 + 0.5) * 255);
      normalData[idx + 3] = 255;

      const r8 = Math.round(rough * 255);
      roughData[idx] = r8;
      roughData[idx + 1] = r8;
      roughData[idx + 2] = r8;
      roughData[idx + 3] = 255;
    }
  }

  const toTexture = (data: Uint8ClampedArray): THREE.CanvasTexture => {
    const canvas = document.createElement('canvas');
    canvas.width = N;
    canvas.height = N;
    const ctx = canvas.getContext('2d');
    if (ctx) {
      ctx.putImageData(new ImageData(data as unknown as Uint8ClampedArray<ArrayBuffer>, N, N), 0, 0);
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.colorSpace = THREE.NoColorSpace;
    tex.anisotropy = anisotropy;
    tex.needsUpdate = true;
    return tex;
  };

  const alphaMap = toTexture(alphaData);
  const normalMap = toTexture(normalData);
  const roughnessMap = toTexture(roughData);
  return {
    alphaMap,
    normalMap,
    roughnessMap,
    dispose: () => {
      alphaMap.dispose();
      normalMap.dispose();
      roughnessMap.dispose();
    },
  };
}
