import { addGlassRimAttribute, configureGlass, createTemperedGlass } from './interiorLighting';
import { getCaseProfile } from '../domain/caseProfiles';
import type { CaseId, QualityTier } from '../domain/types';
import * as THREE from 'three';
import { disposeObject3D, TEXTURE_MAP_KEYS } from '../core/disposeThree';
import { enablePerforatedCoverage, setPerforatedCoverage } from './perforatedCoverage';
import type { AluminumGrainSet, PerforatedMeshTextureSet, PerforatedVariant } from './pbrTextures';
import type { CaseFinishSpec, CaseFixedPartSpec, CustomCaseFinish, CustomFinishTextureId } from '../domain/types';

export function isNearBlack(color: THREE.Color): boolean {
  return color.r <= 0.02 && color.g <= 0.02 && color.b <= 0.02;
}

type MaterialRole = 'alu' | 'rail' | 'glass' | 'frost' | 'carbon' | 'fixed' | 'other';

interface CaseMaterialSource {
  name: string;
  role: MaterialRole;
  perf: boolean;
  standard?: {
    color: THREE.Color;
    metalness: number;
    roughness: number;
    roughnessMap: THREE.Texture | null;
    bumpMap: THREE.Texture | null;
    bumpScale: number;
  };
}

export interface CaseMaterialEntry {
  material: THREE.Material;
  source: CaseMaterialSource;
  role: MaterialRole;
  bucket: 'outer' | 'chassis';
  origTransparent: boolean;
  origOpacity: number;
  origDepthWrite: boolean;
  origSinglePass: boolean;
}

export interface CaseMaterials {
  entries: CaseMaterialEntry[];
  sourceTextures: Set<THREE.Texture>;
}

function classifySource(name: string, perf: boolean, caseId: string): MaterialRole {
  if (name.toLowerCase().includes('glass')) return 'glass';
  if (name.startsWith('SFF_Case_Fixed_')) return 'fixed';
  if (name === 'SFF_Case_Primary' || name === 'SFF_Mood_Grille') return 'alu';
  if (name === 'SFF_Case_Secondary') return 'carbon';
  if (perf) return name.includes('Top') ? 'frost' : 'carbon';
  if (name.includes('6061')) return 'alu';
  if (name.includes('Satin graphite')) return 'rail';
  if (name.startsWith('Frost')) return 'frost';
  const override = getCaseProfile(caseId as CaseId).classifyMaterialRoleOverride(name);
  if (override) return override;
  return 'other';
}

export function prepareCaseMaterials(
  nodes: ReadonlyArray<{ object: THREE.Object3D; partGroup: number }>,
  caseId: string,
  getPerfTextures: (variant: PerforatedVariant) => PerforatedMeshTextureSet,
  sharedTextures: ReadonlySet<THREE.Texture>,
  tier: QualityTier = 'high'
): CaseMaterials {
  const byKey = new Map<string, CaseMaterialEntry>();
  const originals = new Set<THREE.Material>();
  const sourceTextures = new Set<THREE.Texture>();

  for (const { object, partGroup } of nodes) {
    const bucket = partGroup >= 7 ? 'chassis' : 'outer';
    object.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      const entries = mats.map((original: THREE.Material) => {
        const windowPanel = /glass/i.test(obj.name) ||
          (original.transparent && /window|side.?panel|panel.?side/i.test(obj.name + ' ' + original.name));
        const key = `${original.uuid}:${bucket}:${windowPanel}`;
        const existing = byKey.get(key);
        if (existing) return existing;

        originals.add(original);
        for (const mapKey of TEXTURE_MAP_KEYS) {
          const tex = (original as unknown as Record<string, unknown>)[mapKey];
          if (tex instanceof THREE.Texture && !sharedTextures.has(tex)) sourceTextures.add(tex);
        }

        // The renderer names further perforation patterns SFF_Perf_Mesh__2, __3, ...
        const name = original.name;
        const perf = name.startsWith('T1 Perf') || /^SFF_Perf_Mesh(?:__\d+)?$/.test(name) ||
          name.startsWith('SFF_Case_Fixed_Mesh');
        const role = windowPanel ? 'glass' : classifySource(name, perf, caseId);
        const source: CaseMaterialSource = { name, role, perf };
        const material = role === 'glass'
          ? createTemperedGlass(name, tier)
          : original.clone();

        if (role !== 'glass' && material instanceof THREE.MeshStandardMaterial) {
          // Three clones userData, but drops the shader callbacks those flags describe.
          delete material.userData.bakedOcclusion;
          delete material.userData.perforatedCoverage;
          material.fog = false;
          material.envMapIntensity = role === 'rail' ? 1.24 : perf ? .97 : 1.14;
          if (!material.roughnessMap && !material.metalnessMap) {
            if (/anodized|anodised/i.test(name) && !/mirror/i.test(name)) {
              material.metalness = .86;
              material.roughness = .31;
            } else if (/plastic.*matte/i.test(name)) {
              material.metalness = .035;
              material.roughness = .62;
              material.envMapIntensity = .92;
            }
          }
          source.standard = {
            color: material.color.clone(),
            metalness: material.metalness,
            roughness: material.roughness,
            roughnessMap: material.roughnessMap,
            bumpMap: material.bumpMap,
            bumpScale: material.bumpScale,
          };
          if (perf && !name.startsWith('T1 Perf') && (material.map || material.alphaMap)) {
            // Preserve authored cutouts and the UV transform of quantized GLBs.
            material.alphaTest = 0.25;
            material.depthWrite = true;
            material.transparent = false;
            material.side = THREE.DoubleSide;
            enablePerforatedCoverage(material);
          } else if (perf) {
            const tex = getPerfTextures(name.includes('Side') ? 'fine-hex' : 'coarse-round');
            // T1's own baseColorTexture is only an offline preview: alphaMap is the single hole source
            material.map = null;
            material.alphaMap = tex.alphaMap;
            material.normalMap = tex.normalMap;
            material.normalScale.set(1, 1);
            material.roughnessMap = tex.roughnessMap;
            material.alphaTest = 0.48;
            material.depthWrite = true;
            material.transparent = false;
            material.side = THREE.DoubleSide;
            enablePerforatedCoverage(material);
          }
        }

        const entry: CaseMaterialEntry = {
          material, source, role, bucket,
          origTransparent: material.transparent,
          origOpacity: material.opacity,
          origDepthWrite: material.depthWrite,
          origSinglePass: material.forceSinglePass,
        };
        byKey.set(key, entry);
        return entry;
      });

      obj.userData.caseMaterialSources = entries.map(({ source }) => ({
        name: source.name, role: source.role, color: source.standard?.color.getHex(),
      }));
      obj.material = Array.isArray(obj.material)
        ? entries.map((entry) => entry.material)
        : entries[0].material;
      obj.userData._isGlass = entries.some((entry) => entry.source.role === 'glass');
      if (obj.userData._isGlass) {
        obj.renderOrder = 2;
        addGlassRimAttribute(obj);
      }
      obj.castShadow = !obj.userData._isGlass;
      obj.receiveShadow = true;
    });
  }

  // Clones share GLB textures. Keep the originals' textures until the entire case is retired.
  for (const original of originals) original.dispose();
  return { entries: [...byKey.values()], sourceTextures };
}

/** The three user-paintable colours of a case. */
type PaintZone = 'primary' | 'secondary' | 'rail';

/** Parts painted by zone colour only: wood, textile and mesh keep their authored surface. */
const COLOR_ONLY_ZONES: Readonly<Record<string, PaintZone>> = {
  SFF_North_Trim: 'rail',
  SFF_North_Screen: 'primary',
  SFF_North_Side: 'primary',
  SFF_Ridge_Textile: 'secondary',
  SFF_Mood_Textile: 'secondary',
};

const ROLE_ZONES: Partial<Record<MaterialRole, PaintZone>> = {
  // `frost` (FormD T1 shells) takes the primary colour just like `alu`.
  alu: 'primary', frost: 'primary', carbon: 'secondary', rail: 'rail',
};

/** Single source of truth for which colour a material takes; null for fixed, glass and unpainted parts. */
function paintZoneOf({ role, source }: Pick<CaseMaterialEntry, 'role' | 'source'>): PaintZone | null {
  if (role === 'fixed') return null;
  return COLOR_ONLY_ZONES[source.name] ?? ROLE_ZONES[role] ?? null;
}

export function reclassifyCaseMaterials(
  entries: readonly CaseMaterialEntry[],
  fixedParts: readonly CaseFixedPartSpec[],
  grain: AluminumGrainSet
): void {
  for (const entry of entries) {
    const { material, source } = entry;
    if (source.role === 'glass') continue;
    const fixedPart = source.role === 'fixed' ? undefined : fixedParts.find(
      (part) => part.materialMatch?.some((prefix) => prefix.trim() && source.name.startsWith(prefix))
    );
    entry.role = fixedPart ? 'fixed' : source.role;
    const base = source.standard;
    if (!(material instanceof THREE.MeshStandardMaterial) || !base) continue;

    material.color.copy(base.color);
    material.metalness = base.metalness;
    material.roughness = base.roughness;
    if (!source.perf) {
      material.roughnessMap = base.roughnessMap;
      material.bumpMap = base.bumpMap;
      material.bumpScale = base.bumpScale;
    }

    if (fixedPart?.hex) {
      material.color.set(fixedPart.hex);
      if (source.perf) {
        material.metalness = 0.52;
        material.roughness = 0.42;
      }
    } else if (!source.perf && entry.role !== 'fixed') {
      if (entry.role === 'alu' || entry.role === 'rail' || entry.role === 'frost') {
        material.roughnessMap = grain.roughnessMap;
        material.bumpMap = grain.bumpMap;
        material.bumpScale = entry.role === 'rail' ? 0.00006 : 0.00008;
      } else if (source.name.includes('Champagne')) {
        material.metalness = 0.88;
        material.roughness = 0.24;
      } else if (source.name.includes('Vermilion')) {
        material.roughness = 0.26;
        material.metalness = 0.18;
      }
    }
    material.needsUpdate = true;
  }
}

export function applyCaseFinish(
  entries: readonly CaseMaterialEntry[],
  finish: CaseFinishSpec
): void {
  for (const entry of entries) {
    const { material, role, source } = entry;
    if (source.name.startsWith('SFF_X50_Foot_')) {
      const round = finish.id.endsWith('-milk') || finish.id === 'astral-orange';
      material.visible = source.name.endsWith('Round') === round;
      material.transparent = entry.origTransparent = false;
      material.opacity = entry.origOpacity = 1;
      material.depthWrite = entry.origDepthWrite = true;
      if (material instanceof THREE.MeshStandardMaterial) material.color.set(finish.albedoHex);
    }
    const mesh = finish.id.endsWith('-mesh');
    if (source.name === 'SFF_North_Side') {
      material.visible = mesh;
      material.opacity = entry.origOpacity = 1;
    }
    if (source.name.startsWith('SFF_Glass_North')) {
      material.visible = !mesh;
      material.name = finish.id === 'snow' ? 'SFF_Glass_North_Clear' : 'SFF_Glass_North_LightTint';
    }
    if (!(material instanceof THREE.MeshStandardMaterial)) continue;
    if (finish.id === 'original' && source.standard && role !== 'fixed') {
      material.color.copy(source.standard.color);
      material.metalness = source.standard.metalness;
      material.roughness = source.standard.roughness;
      continue;
    }
    const zone = paintZoneOf(entry);
    if (!zone) continue;
    material.color.set({ primary: finish.albedoHex, secondary: finish.secondaryHex, rail: finish.railHex }[zone]);
    if (source.name in COLOR_ONLY_ZONES) continue;
    if (zone === 'primary') {
      material.metalness = finish.metalness;
      material.roughness = finish.roughness;
    } else if (zone === 'secondary') {
      const metalness = finish.secondaryMetalness ?? finish.metalness;
      material.metalness = source.perf ? Math.min(metalness, 0.7) : metalness;
      material.roughness = finish.secondaryRoughness ?? finish.roughness;
    }
  }
}

export const CUSTOM_TEXTURE_PRESETS: ReadonlyArray<{
  id: CustomFinishTextureId; label: string; shortLabel: string; metalness: number; roughness: number;
}> = [
  { id: 'anodized', label: '아노다이징', shortLabel: '아노다이징', metalness: 0.86, roughness: 0.31 },
  { id: 'powder-coat', label: '파우더코트', shortLabel: '파우더코트', metalness: 0.12, roughness: 0.58 },
  { id: 'cerakote-matte', label: '세라코트 무광', shortLabel: '세라코트', metalness: 0.2, roughness: 0.78 },
  { id: 'brushed-metal', label: '브러시드 메탈', shortLabel: '브러시드', metalness: 0.94, roughness: 0.42 },
  { id: 'satin-gloss', label: '새틴 글로스', shortLabel: '새틴', metalness: 0.45, roughness: 0.18 },
];

export const CUSTOM_COLOR_SWATCHES: ReadonlyArray<{
  id: string; label: string; primaryHex: string; secondaryHex: string; railHex: string;
  texturePreset?: CustomFinishTextureId;
}> = [
  { id: 'stealth-black', label: '스텔스 블랙', primaryHex: '#16181b', secondaryHex: '#0c0d0f', railHex: '#2a2d32', texturePreset: 'cerakote-matte' },
  { id: 'arctic-white', label: '아틱 화이트', primaryHex: '#e9ecef', secondaryHex: '#cfd4da', railHex: '#b8bec6', texturePreset: 'powder-coat' },
  { id: 'sakura-pink', label: '사쿠라 핑크', primaryHex: '#e8a7bd', secondaryHex: '#c9798f', railHex: '#f4d3de', texturePreset: 'powder-coat' },
  { id: 'ocean-blue', label: '오션 블루', primaryHex: '#1f5fa8', secondaryHex: '#123a68', railHex: '#8fb5e2', texturePreset: 'anodized' },
  { id: 'forest-green', label: '포레스트 그린', primaryHex: '#2f5d46', secondaryHex: '#1b3a2b', railHex: '#9bb8a6', texturePreset: 'cerakote-matte' },
  { id: 'sunset-orange', label: '선셋 오렌지', primaryHex: '#e8601c', secondaryHex: '#2b2018', railHex: '#f2a36b', texturePreset: 'anodized' },
  { id: 'titanium', label: '티타늄 그레이', primaryHex: '#8a8f96', secondaryHex: '#4b5057', railHex: '#c4c8cd', texturePreset: 'brushed-metal' },
  { id: 'champagne', label: '샴페인 골드', primaryHex: '#c9ad7c', secondaryHex: '#8c7650', railHex: '#e6d3ab', texturePreset: 'satin-gloss' },
];

export const TWO_TONE_SWATCHES: ReadonlyArray<{
  id: string; label: string; primaryHex: string; secondaryHex: string; railHex: string;
  texturePreset: CustomFinishTextureId; secondaryTexturePreset: CustomFinishTextureId;
}> = [
  { id: 'silver-black', label: '실버 / 블랙', primaryHex: '#c4c8cc', secondaryHex: '#15171a', railHex: '#d6d9dc', texturePreset: 'anodized', secondaryTexturePreset: 'powder-coat' },
  { id: 'white-walnut', label: '화이트 / 월넛', primaryHex: '#eceeec', secondaryHex: '#5b3a26', railHex: '#b9a892', texturePreset: 'powder-coat', secondaryTexturePreset: 'cerakote-matte' },
  { id: 'titanium-obsidian', label: '티타늄 / 옵시디언', primaryHex: '#8a8781', secondaryHex: '#101114', railHex: '#5a5a5c', texturePreset: 'brushed-metal', secondaryTexturePreset: 'satin-gloss' },
  { id: 'champagne-graphite', label: '샴페인 / 그래파이트', primaryHex: '#c9ad7c', secondaryHex: '#33363b', railHex: '#e2cfa8', texturePreset: 'anodized', secondaryTexturePreset: 'cerakote-matte' },
  { id: 'black-copper', label: '블랙 / 코퍼', primaryHex: '#17181b', secondaryHex: '#a8623c', railHex: '#2a2c30', texturePreset: 'cerakote-matte', secondaryTexturePreset: 'brushed-metal' },
  { id: 'navy-silver', label: '네이비 / 실버', primaryHex: '#1c2f4d', secondaryHex: '#bfc4ca', railHex: '#8d96a3', texturePreset: 'anodized', secondaryTexturePreset: 'anodized' },
];

/** Case-side inputs of the interior darkening: inner chassis materials and how open the closed shell is. */
export function describeCavity(entries: readonly CaseMaterialEntry[]) {
  return {
    materials: entries.filter((entry) => entry.bucket === 'chassis' && entry.role !== 'glass').map((entry) => entry.material),
    perforated: entries.some((entry) => entry.bucket === 'outer' && entry.source.perf),
    glazed: entries.some((entry) => entry.source.role === 'glass'),
  };
}

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

type PaintableEntry = Pick<CaseMaterialEntry, 'role' | 'bucket' | 'source'>;

/** True when the shell has separately painted primary and secondary zones (fixed parts never count). */
export function hasTwoToneZones(entries: readonly PaintableEntry[]): boolean {
  const zones = new Set(entries.filter((entry) => entry.bucket === 'outer').map(paintZoneOf));
  return zones.has('primary') && zones.has('secondary');
}

/** Two-tone painting is offered for official two-tone colorways and for shells with two paintable zones. */
export function supportsTwoTonePaint(
  finishes: readonly Pick<CaseFinishSpec, 'isTwoTone'>[],
  entries: readonly PaintableEntry[] = [],
): boolean {
  return finishes.some((finish) => finish.isTwoTone) || hasTwoToneZones(entries);
}

/** The same paint without the separate surface of the secondary zone. */
export function withoutTwoToneSurface(custom: CustomCaseFinish): CustomCaseFinish {
  const {
    twoToneEnabled: _enabled, secondaryTexturePreset: _preset, secondaryMetalness: _metalness,
    secondaryRoughness: _roughness, ...rest
  } = custom;
  return rest;
}

/** Exchanges the two zones' colors, and their surface finishes too when the secondary has its own. */
export function swapCustomFinishZones(custom: CustomCaseFinish): CustomCaseFinish {
  const next = { ...custom, primaryHex: custom.secondaryHex, secondaryHex: custom.primaryHex };
  if (!custom.twoToneEnabled) return next;
  return {
    ...next,
    metalness: custom.secondaryMetalness ?? custom.metalness,
    roughness: custom.secondaryRoughness ?? custom.roughness,
    texturePreset: custom.secondaryTexturePreset,
    secondaryMetalness: custom.metalness,
    secondaryRoughness: custom.roughness,
    secondaryTexturePreset: custom.texturePreset,
  };
}

export function createCustomFinishFromBase(base: CaseFinishSpec, enabled = false): CustomCaseFinish {
  return {
    enabled,
    primaryHex: base.albedoHex,
    secondaryHex: base.secondaryHex,
    railHex: base.railHex,
    metalness: clamp(base.metalness, 0, 1),
    roughness: clamp(base.roughness, 0.05, 0.95),
  };
}

/** Keeps `base.id` so id-driven logic (e.g. Fractal North `-mesh` variants) still works. */
export function resolveEffectiveCaseFinish(
  base: CaseFinishSpec, custom?: CustomCaseFinish,
  /** False for single-tone shells: a second surface left over from another case is ignored. */
  twoTone = true,
): CaseFinishSpec {
  if (!custom?.enabled) return base;
  return {
    id: base.id === 'original' ? 'custom' : base.id,
    label: '커스텀 도색',
    swatchHex: custom.primaryHex,
    albedoHex: custom.primaryHex,
    secondaryHex: custom.secondaryHex,
    railHex: custom.railHex,
    metalness: clamp(custom.metalness, 0, 1),
    roughness: clamp(custom.roughness, 0.05, 0.95),
    ...(twoTone && custom.twoToneEnabled ? {
      secondaryMetalness: clamp(custom.secondaryMetalness ?? custom.metalness, 0, 1),
      secondaryRoughness: clamp(custom.secondaryRoughness ?? custom.roughness, 0.05, 0.95),
    } : {}),
  };
}

export function disposeCaseModel(
  root: THREE.Object3D,
  materials: CaseMaterials | null,
  sharedTextures: ReadonlySet<THREE.Texture>
): void {
  const sourceTextures = materials?.sourceTextures ?? [];
  disposeObject3D(root, new Set([...sharedTextures, ...sourceTextures]));
  for (const texture of sourceTextures) {
    if (!sharedTextures.has(texture)) texture.dispose();
  }
}

/**
 * X-ray shell opacity: glass is reconfigured, every other case material turns transparent (chassis slightly more
 * opaque) below 0.99 and is restored to its authored state above. `needsUpdate` only when the X-ray mode flips.
 */
export function applyCaseOpacity(
  entries: readonly CaseMaterialEntry[],
  opacity: number,
  crossedThreshold: boolean,
  qualityTier: QualityTier,
  rtLightingEnabled: boolean,
): void {
  const nextIsXray = opacity < 0.99;
  for (const entry of entries) {
    if (entry.role === 'glass' && entry.material instanceof THREE.MeshPhysicalMaterial) {
      configureGlass(entry.material, qualityTier, opacity, rtLightingEnabled);
      continue;
    }
    const mat = entry.material;
    // Avoid Three's separate back/front transparent draws on the X-ray shell.
    mat.forceSinglePass = nextIsXray || entry.origSinglePass;
    if (mat.userData.perforatedCoverage) setPerforatedCoverage(mat, !nextIsXray);
    if (nextIsXray) {
      const targetOpacity =
        entry.bucket === 'chassis' ? Math.min(1, opacity + 0.25) : opacity;
      mat.transparent = true;
      mat.opacity = targetOpacity;
      mat.depthWrite = false;
    } else {
      mat.transparent = entry.origTransparent;
      mat.opacity = entry.origOpacity;
      mat.depthWrite = entry.origDepthWrite;
    }
    if (crossedThreshold) {
      mat.needsUpdate = true;
    }
  }
}
