import * as THREE from 'three';
import type { CableStyleId } from '../domain/types';

export interface CableStyleDef {
  id: CableStyleId;
  label: string;
  primaryHex: string;
  accentHex: string;
  combHex: string;
  /** Strand radius relative to a sleeved lead of the same pitch. */
  strandScale?: number;
  finish: 'sleeved' | 'silicon' | 'silver';
}

export const CABLE_STYLES: Record<CableStyleId, CableStyleDef> = {
  'carbon-black': {
    id: 'carbon-black',
    label: '블랙',
    // Neutral lifted charcoal so braided weave & grazing sheen separate wires against black hardware.
    primaryHex: '#2c2e32',
    accentHex: '#35383e',
    combHex: '#15171b',
    finish: 'sleeved',
  },
  'titanium-grey': {
    id: 'titanium-grey',
    label: '그레이',
    primaryHex: '#555c68',
    accentHex: '#737c8c',
    combHex: '#181b21',
    finish: 'sleeved',
  },
  'black-vermilion': {
    id: 'black-vermilion',
    label: '레드 포인트',
    primaryHex: '#2c2e32',
    accentHex: '#c8341b',
    combHex: '#15171b',
    finish: 'sleeved',
  },
  'unsleeved-silicon': {
    id: 'unsleeved-silicon',
    label: '무슬리빙',
    primaryHex: '#22252b',
    accentHex: '#292d35',
    combHex: '#14161a',
    strandScale: 0.78,
    finish: 'silicon',
  },
  'silver-plated': {
    id: 'silver-plated',
    label: '은도금',
    primaryHex: '#c8ced6',
    accentHex: '#e2e6eb',
    combHex: '#1d2027',
    strandScale: 0.86,
    finish: 'silver',
  },
  'pure-white': {
    id: 'pure-white',
    label: '화이트',
    primaryHex: '#e8eaed',
    accentHex: '#d5d8de',
    combHex: '#cfd4dc',
    finish: 'sleeved',
  },
};

/** Physical length of one weave texture tile along a wire (metres). */
export const SLEEVE_WEAVE_TILE_M = 0.0052;

interface BraidedTextureSet {
  normalMap: THREE.CanvasTexture;
  roughnessMap: THREE.CanvasTexture;
  weaveAlpha: Float32Array;
  size: number;
  aoLut: THREE.DataTexture;
}

let cachedTextures: BraidedTextureSet | null = null;
const tintedAlbedos = new Map<string, THREE.CanvasTexture>();

function getTintedWeaveMap(hex: string, tex: BraidedTextureSet, contrast: number): THREE.CanvasTexture {
  const key = `${hex}|${contrast.toFixed(2)}`;
  const existing = tintedAlbedos.get(key);
  if (existing) return existing;
  const { size, weaveAlpha } = tex;
  const base = new THREE.Color(hex);
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d')!;
  const img = ctx.createImageData(size, size);
  const r0 = base.r * 255;
  const g0 = base.g * 255;
  const b0 = base.b * 255;
  for (let i = 0; i < size * size; i++) {
    // Modulate albedo around base color so weave valleys darken slightly and filament crests catch studio light.
    const gain = 1 - contrast * 0.65 + weaveAlpha[i] * contrast;
    const idx = i * 4;
    img.data[idx] = Math.min(255, Math.max(0, Math.round(r0 * gain)));
    img.data[idx + 1] = Math.min(255, Math.max(0, Math.round(g0 * gain)));
    img.data[idx + 2] = Math.min(255, Math.max(0, Math.round(b0 * gain)));
    img.data[idx + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  const map = new THREE.CanvasTexture(canvas);
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 4;
  tintedAlbedos.set(key, map);
  return map;
}

/**
 * Generates high-resolution procedural PBR maps for PET/paracord braided sleeving:
 * - Tangent-space normal map depicting diagonal +/-45° over-under woven monofilaments
 * - Matching roughness map (silky filament crests vs matte weave valleys)
 * - 1D linear AO LUT sampled by `uv1.x` for baked per-strand crevice occlusion
 */
function getBraidedTextures(): BraidedTextureSet | null {
  if (typeof document === 'undefined') return null;
  if (cachedTextures) return cachedTextures;

  const size = 256;
  const heightField = new Float32Array(size * size);

  // Build 2x2 twill herringbone PET monofilament weave heightfield.
  const bands = 4; // 4 diagonal braids per tile -> ~1.05 mm visible braid rib per SLEEVE_WEAVE_TILE_M
  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      // Rotate coordinates +/-45° for braided strands
      const aCoord = (u + v) * bands;
      const bCoord = (u - v + 4) * bands;

      const aCell = Math.floor(aCoord);
      const bCell = Math.floor(bCoord);
      const aFrac = aCoord - aCell;
      const bFrac = bCoord - bCell;

      // Cross-section of a 3-filament flat PET ribbon (rounded profile with subtle micro-grooves)
      const ribbonProfile = (f: number) => {
        const arch = Math.sin(f * Math.PI);
        const micro = 0.88 + 0.12 * Math.cos((f - 0.5) * Math.PI * 6);
        return Math.pow(Math.max(0, arch), 0.65) * micro;
      };

      const profA = ribbonProfile(aFrac);
      const profB = ribbonProfile(bFrac);

      // Over-under interlacing pattern (2/2 twill diamond)
      const aOver = ((aCell + bCell) & 1) === 0;
      const undulationA = 0.5 + 0.5 * Math.cos((bFrac - 0.5) * Math.PI);
      const undulationB = 0.5 + 0.5 * Math.cos((aFrac - 0.5) * Math.PI);

      const hA = profA * (aOver ? 0.72 + 0.28 * undulationA : 0.36 * (1 - 0.4 * undulationA));
      const hB = profB * (!aOver ? 0.72 + 0.28 * undulationB : 0.36 * (1 - 0.4 * undulationB));

      heightField[y * size + x] = Math.max(hA, hB);
    }
  }

  // Convert heightfield into tangent-space normal map + roughness map
  const normCanvas = document.createElement('canvas');
  normCanvas.width = size;
  normCanvas.height = size;
  const normCtx = normCanvas.getContext('2d')!;
  const normImg = normCtx.createImageData(size, size);

  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = size;
  roughCanvas.height = size;
  const roughCtx = roughCanvas.getContext('2d')!;
  const roughImg = roughCtx.createImageData(size, size);

  const sampleH = (x: number, y: number) => heightField[((y + size) % size) * size + ((x + size) % size)];
  const strength = 2.6;

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const h = sampleH(x, y);
      const dx = (sampleH(x + 1, y) - sampleH(x - 1, y)) * strength;
      const dy = (sampleH(x, y + 1) - sampleH(x, y - 1)) * strength;
      const invLen = 1 / Math.hypot(dx, dy, 1);
      const nx = -dx * invLen;
      const ny = -dy * invLen;
      const nz = invLen;

      const idx = (y * size + x) * 4;
      normImg.data[idx] = Math.round((nx * 0.5 + 0.5) * 255);
      normImg.data[idx + 1] = Math.round((ny * 0.5 + 0.5) * 255);
      normImg.data[idx + 2] = Math.round((nz * 0.5 + 0.5) * 255);
      normImg.data[idx + 3] = 255;

      // Filament crests are silkier (~0.56 roughness), valleys are matte (~0.94)
      const rough = THREE.MathUtils.clamp(0.94 - h * 0.38, 0.48, 0.96);
      const rv = Math.round(rough * 255);
      roughImg.data[idx] = rv;
      roughImg.data[idx + 1] = rv;
      roughImg.data[idx + 2] = rv;
      roughImg.data[idx + 3] = 255;
    }
  }

  normCtx.putImageData(normImg, 0, 0);
  roughCtx.putImageData(roughImg, 0, 0);

  const normalMap = new THREE.CanvasTexture(normCanvas);
  normalMap.wrapS = normalMap.wrapT = THREE.RepeatWrapping;
  normalMap.colorSpace = THREE.NoColorSpace;
  normalMap.anisotropy = 4;

  const roughnessMap = new THREE.CanvasTexture(roughCanvas);
  roughnessMap.wrapS = roughnessMap.wrapT = THREE.RepeatWrapping;
  roughnessMap.colorSpace = THREE.NoColorSpace;
  roughnessMap.anisotropy = 4;

  // 1D linear ramp LUT for baked per-vertex AO stored in uv1.x (channel = 1).
  // Three.js r176 applies aoMap to indirect diffuse, env specular, AND sheen!
  const lutW = 64;
  const lutData = new Uint8Array(lutW * 4);
  for (let i = 0; i < lutW; i++) {
    const v = Math.round((i / (lutW - 1)) * 255);
    lutData[i * 4] = v;
    lutData[i * 4 + 1] = v;
    lutData[i * 4 + 2] = v;
    lutData[i * 4 + 3] = 255;
  }
  const aoLut = new THREE.DataTexture(lutData, lutW, 1, THREE.RGBAFormat);
  aoLut.channel = 1;
  aoLut.minFilter = THREE.LinearFilter;
  aoLut.magFilter = THREE.LinearFilter;
  aoLut.wrapS = THREE.ClampToEdgeWrapping;
  aoLut.wrapT = THREE.ClampToEdgeWrapping;
  aoLut.colorSpace = THREE.NoColorSpace;
  aoLut.needsUpdate = true;

  cachedTextures = { normalMap, roughnessMap, weaveAlpha: heightField, size, aoLut };
  return cachedTextures;
}

/**
 * Every material the in-case cables use. One set is shared by all bundles so that static meshes merge into
 * one draw call per material.
 */
export interface CableMaterials {
  sleeve: THREE.Material;
  accent: THREE.Material;
  /** Connector housings and combs */
  plastic: THREE.Material;
  /** Sense pins, crimp contacts, connector shells */
  metal: THREE.Material;
  /** Fan, pump and front I/O leads */
  lead: THREE.Material;
  ribbonDark: THREE.Material;
  ribbonLight: THREE.Material;
}

export function createCableMaterials(styleId: CableStyleId): CableMaterials {
  const style = CABLE_STYLES[styleId];
  const tex = getBraidedTextures();

  const strand = (color: string): THREE.Material => {
    if (style.finish === 'silver') {
      return new THREE.MeshPhysicalMaterial({
        color,
        metalness: 0.68,
        roughness: 0.28,
        clearcoat: 0.9,
        clearcoatRoughness: 0.14,
        normalMap: tex?.normalMap ?? null,
        normalScale: new THREE.Vector2(0.45, 0.45),
        aoMap: tex?.aoLut ?? null,
        aoMapIntensity: 0.85,
      });
    }
    if (style.finish === 'silicon') {
      return new THREE.MeshPhysicalMaterial({
        color,
        roughness: 0.58,
        metalness: 0.0,
        sheen: 0.2,
        sheenRoughness: 0.65,
        sheenColor: new THREE.Color('#6a7280'),
        aoMap: tex?.aoLut ?? null,
        aoMapIntensity: 0.9,
      });
    }
    const isLight = styleId === 'pure-white';
    const albedoMap = tex ? getTintedWeaveMap(color, tex, isLight ? 0.16 : 0.34) : null;
    return new THREE.MeshPhysicalMaterial({
      color: albedoMap ? '#ffffff' : color,
      map: albedoMap,
      roughness: 1.0, // modulated by roughnessMap (0.56 crests .. 0.94 valleys)
      metalness: 0.0,
      normalMap: tex?.normalMap ?? null,
      normalScale: new THREE.Vector2(isLight ? 0.88 : 1.15, isLight ? 0.88 : 1.15),
      roughnessMap: tex?.roughnessMap ?? null,
      sheen: isLight ? 0.32 : 0.58,
      sheenRoughness: 0.46,
      sheenColor: new THREE.Color(isLight ? '#ffffff' : styleId === 'titanium-grey' ? '#bcc4d0' : '#8b929e'),
      aoMap: tex?.aoLut ?? null,
      aoMapIntensity: isLight ? 0.82 : 0.94,
    });
  };

  const sleeve = strand(style.primaryHex);
  return {
    sleeve,
    // Only the two-tone style needs a second strand material (and its extra draw call).
    accent: styleId === 'black-vermilion' ? strand(style.accentHex) : sleeve,
    // Keep connector housing slightly darker and silkier satin nylon so it visually separates from woven sleeves.
    plastic: new THREE.MeshStandardMaterial({
      color: style.combHex,
      roughness: 0.36,
      metalness: 0.04,
      aoMap: tex?.aoLut ?? null,
      aoMapIntensity: 0.65,
    }),
    metal: new THREE.MeshStandardMaterial({ color: '#a88450', metalness: 0.72, roughness: 0.38 }),
    lead: new THREE.MeshStandardMaterial({ color: '#1b1e23', roughness: 0.72 }),
    ribbonDark: new THREE.MeshStandardMaterial({ color: '#171a20', roughness: 0.58, metalness: 0.05 }),
    ribbonLight: new THREE.MeshStandardMaterial({ color: '#cdd2d9', roughness: 0.52, metalness: 0.05 }),
  };
}

/** Frees the materials that ended up on no mesh; shared cached textures stay alive across rebuilds. */
export function disposeUnusedCableMaterials(materials: CableMaterials, root: THREE.Object3D): void {
  const used = new Set<THREE.Material>();
  root.traverse((node) => {
    if (node instanceof THREE.Mesh) used.add(node.material as THREE.Material);
  });
  for (const material of new Set(Object.values(materials) as THREE.Material[])) {
    if (used.has(material)) continue;
    material.dispose();
  }
}
