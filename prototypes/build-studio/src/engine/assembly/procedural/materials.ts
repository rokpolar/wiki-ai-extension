import * as THREE from 'three';
import type { HardwareCatalogItem, PartFinishId } from '../../domain/types';
import { isNativePartFinish, resolvePartFinish } from '../../domain/partFinishes';
import { PROCEDURAL_DATUM_ADAPTERS } from '../../domain/datumDefaults';
import { MATE_NODE, SPEC_VERSION } from '../matingSystem';

export interface PartFinishOverride {
  bodyHex: string;
  accentHex: string;
  metalness: number;
  roughness: number;
}

/** Procedural-part finish overrides ('default' keeps each part's own colors). Fallback for finishes without a spec. */
export const PART_FINISH_OVERRIDES: Record<PartFinishId, PartFinishOverride | null> = {
  default: null,
  'matte-black': { bodyHex: '#1a1d22', accentHex: '#2a2f37', metalness: 0.35, roughness: 0.62 },
  'arctic-white': { bodyHex: '#e6e9ee', accentHex: '#c4cad3', metalness: 0.3, roughness: 0.45 },
  'anodized-silver': { bodyHex: '#b8bfca', accentHex: '#8f98a5', metalness: 0.85, roughness: 0.28 },
  'copper-edition': { bodyHex: '#b8683c', accentHex: '#d17c4c', metalness: 0.88, roughness: 0.28 },
};

/** Colours a procedural part takes for `finishId`, or null to keep its own. */
export function resolvePartFinishOverride(
  item: HardwareCatalogItem | null, finishId: PartFinishId | undefined,
): PartFinishOverride | null {
  if (!finishId || isNativePartFinish(item, finishId)) return null;
  const legacy = Object.hasOwn(PART_FINISH_OVERRIDES, finishId) ? PART_FINISH_OVERRIDES[finishId] : null;
  const spec = resolvePartFinish(item, finishId);
  // `buildCpuCooler` recognizes the copper edition by identity.
  const ownSpec = item?.finishes?.some((finish) => finish.id === finishId);
  if (!spec || (finishId === 'copper-edition' && !ownSpec)) return legacy;
  return { bodyHex: spec.albedoHex, accentHex: spec.secondaryHex, metalness: spec.metalness, roughness: spec.roughness };
}

export type DatumAdapterKey = keyof typeof PROCEDURAL_DATUM_ADAPTERS;

/** Wraps a builder's authoring-frame group in a datum-frame group whose origin is the part's `mate_primary`. */
export function toDatum(authored: THREE.Group, adapter: DatumAdapterKey, mountInterface: string): THREE.Group {
  const outer = new THREE.Group();
  outer.name = authored.name;
  const a = PROCEDURAL_DATUM_ADAPTERS[adapter];
  authored.name = `${outer.name}_authoring`;
  authored.quaternion.set(...(a.quaternion as readonly [number, number, number, number]));
  authored.position.set(...(a.position as readonly [number, number, number]));
  outer.add(authored);
  addEmpty(outer, MATE_NODE, [0, 0, 0], [0, 0, 0, 1], { role: 'mate', mountInterface, assetSpecVersion: SPEC_VERSION });
  return outer;
}

export function addEmpty(
  parent: THREE.Object3D,
  name: string,
  position: readonly [number, number, number],
  quaternion: readonly [number, number, number, number],
  userData: Record<string, unknown>
): THREE.Object3D {
  const empty = new THREE.Object3D();
  empty.name = name;
  empty.position.set(...position);
  empty.quaternion.set(...quaternion);
  empty.userData = { ...userData };
  parent.add(empty);
  return empty;
}

export function stdMat(
  color: string,
  metalness = 0.25,
  roughness = 0.45,
  extra?: Partial<THREE.MeshStandardMaterialParameters>
): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({
    color,
    metalness,
    roughness,
    fog: false,
    ...extra,
  });
}

export function addBox(
  parent: THREE.Object3D,
  w: number,
  h: number,
  d: number,
  x: number,
  y: number,
  z: number,
  mat: THREE.Material
): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
  m.position.set(x, y, z);
  m.castShadow = true;
  m.receiveShadow = true;
  parent.add(m);
  return m;
}
