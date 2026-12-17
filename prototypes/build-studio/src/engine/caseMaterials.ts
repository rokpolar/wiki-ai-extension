import { createTemperedGlass } from './interiorLighting';
import type { QualityTier } from './types';
import * as THREE from 'three';
import { disposeObject3D, TEXTURE_MAP_KEYS } from './disposeThree';
import type { AluminumGrainSet, PerforatedMeshTextureSet, PerforatedVariant } from './pbrTextures';
import type { CaseFinishSpec, CaseFixedPartSpec } from './types';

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
  if (caseId === 'formd-t1' && name === 'Carbon') return 'carbon';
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

        const name = original.name;
        const perf = name.startsWith('T1 Perf') || name === 'SFF_Perf_Mesh' ||
          name.startsWith('SFF_Case_Fixed_Mesh');
        const role = windowPanel ? 'glass' : classifySource(name, perf, caseId);
        const source: CaseMaterialSource = { name, role, perf };
        const material = role === 'glass'
          ? createTemperedGlass(name, tier)
          : original.clone();

        if (role !== 'glass' && material instanceof THREE.MeshStandardMaterial) {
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
          if (perf) {
            const tex = getPerfTextures(name.includes('Side') ? 'fine-hex' : 'coarse-round');
            // Clear any offline preview baseColorTexture so alphaMap is the single hole source
            material.map = null;
            material.alphaMap = tex.alphaMap;
            material.normalMap = tex.normalMap;
            material.normalScale.set(1, 1);
            material.roughnessMap = tex.roughnessMap;
            material.alphaTest = 0.48;
            material.transparent = false;
            material.side = THREE.DoubleSide;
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
      if (obj.userData._isGlass) obj.renderOrder = 2;
      obj.castShadow = !obj.userData._isGlass;
      obj.receiveShadow = true;
    });
  }

  // Clones share GLB textures. Keep the originals' textures until the entire case is retired.
  for (const original of originals) original.dispose();
  return { entries: [...byKey.values()], sourceTextures };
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
    if (source.name === 'SFF_North_Trim') {
      material.color.set(finish.railHex);
    } else if (source.name === 'SFF_North_Screen' || source.name === 'SFF_North_Side') {
      material.color.set(finish.albedoHex);
    } else if (source.name === 'SFF_Ridge_Textile' || source.name === 'SFF_Mood_Textile') {
      material.color.set(finish.secondaryHex);
    } else if (role === 'alu' || role === 'frost') {
      material.color.set(finish.albedoHex);
      material.metalness = finish.metalness;
      material.roughness = finish.roughness;
    } else if (role === 'carbon') {
      material.color.set(finish.secondaryHex);
      material.metalness = source.perf ? Math.min(finish.metalness, 0.7) : finish.metalness;
      material.roughness = finish.roughness;
    } else if (role === 'rail') {
      material.color.set(finish.railHex);
    }
  }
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
