import { upgradeLegacyGroup } from '../domain/legacyCaseMotion';
import * as THREE from 'three';
import { normalizeCaseMotion } from '../domain/caseMotion.mjs';
import { assetUrl } from '../core/assetUrl';
import { disposeCaseModel, type CaseMaterials } from '../rendering/caseMaterials';
import { getCaseProfile } from '../domain/caseProfiles';
import { CASE_REGISTRY, type CaseDefinition } from '../domain/caseRegistry';
import { blenderMmToThree, ensureBoxUVs } from '../core/geometryUtils';
import { MATE_NODE, extractSocketFrames, type SocketFrame } from './matingSystem';
import { isPlaceholderRiser } from './riserCableBuilder';
import { batchStaticMeshes } from '../core/meshBatcher';
import { createPerforatedMeshTextures, type PerforatedMeshTextureSet, type PerforatedVariant } from '../rendering/pbrTextures';
import type { TrackedNode } from '../core/engineInternals';
import type { CaseId } from '../domain/types';

export function contactShadowScales(width: number, depth: number) {
  return { core: [width * 1.16, depth * 1.16, 1], soft: [width * 1.72, depth * 1.55, 1] } as const;
}

// ---- Fetch ------------------------------------------------------------------------------------------------

// The immutable v1 CDN still has LP-P8's over-budget mesh. Use the optimized build artifact.
function caseAssetUrl(path: string) {
  return path === '/models/LP-P8.glb' && import.meta.env.PROD
    ? import.meta.env.BASE_URL + 'models/LP-P8.glb?motion=2'
    : assetUrl(path);
}

const earlyCaseBuffers = new Map<string, Promise<ArrayBuffer>>();

function fetchArrayBuffer(fullUrl: string, glbUrl: string): Promise<ArrayBuffer> {
  return fetch(fullUrl, { priority: 'high' } as RequestInit).then((res) => {
    if (!res.ok) throw new Error(`Failed to fetch ${glbUrl}: ${res.status} ${res.statusText}`);
    return res.arrayBuffer();
  });
}

/** Kick off high-priority case GLB fetch before WebGL/PMREM init so network overlaps GPU setup. */
export function preloadCaseGlb(glbUrl: string): void {
  const url = caseAssetUrl(glbUrl);
  if (earlyCaseBuffers.has(url)) return;
  const pending = fetchArrayBuffer(url, glbUrl).catch((err) => {
    earlyCaseBuffers.delete(url);
    throw err;
  });
  pending.catch(() => {});
  earlyCaseBuffers.set(url, pending);
}

/** Case GLB bytes: consumes a pending preload when one exists, else fetches. */
export function fetchCaseGlb(glbUrl: string): Promise<ArrayBuffer> {
  const fullUrl = caseAssetUrl(glbUrl);
  const preloaded = earlyCaseBuffers.get(fullUrl);
  if (preloaded) earlyCaseBuffers.delete(fullUrl);
  return preloaded ?? fetchArrayBuffer(fullUrl, glbUrl);
}

export function resolveCaseIdForUrl(glbUrl: string, caseId: CaseId | undefined, fallback: CaseId): CaseId {
  return caseId ?? Object.values(CASE_REGISTRY).find((c) => c.glbUrl === glbUrl)?.id ?? fallback;
}

// ---- Parse / adopt ----------------------------------------------------------------------------------------

/** Perforated-mesh texture set for `variant`, created once and registered as a shared engine texture. */
export function getPerforatedTextures(
  cache: Map<PerforatedVariant, PerforatedMeshTextureSet>,
  sharedEngineTextures: Set<THREE.Texture>,
  variant: PerforatedVariant,
): PerforatedMeshTextureSet {
  let set = cache.get(variant);
  if (!set) {
    set = createPerforatedMeshTextures(variant, 8);
    cache.set(variant, set);
    sharedEngineTextures.add(set.alphaMap);
    sharedEngineTextures.add(set.normalMap);
    sharedEngineTextures.add(set.roughnessMap);
  }
  return set;
}

/** Reads the case's 6-DoF `socket_*` Empties (datum v2). Call BEFORE reparenting the shell groups. */
export function extractCaseSocketFrames(scene: THREE.Object3D, caseId: CaseId): Map<string, SocketFrame> {
  scene.updateMatrixWorld(true);
  const caseFrames = extractSocketFrames(scene);
  getCaseProfile(caseId).augmentSocketFrames(caseFrames);
  return caseFrames;
}

/** Moves every shell group of the parsed case scene under `caseRoot` and tracks its explode / spine motion. */
export function adoptCaseNodes(
  scene: THREE.Object3D,
  caseDef: CaseDefinition,
  caseRoot: THREE.Object3D,
): { nodes: TrackedNode[]; triCount: number; meshCount: number; caseDef: CaseDefinition } {
  const nodes: TrackedNode[] = [];
  let triCount = 0;
  let meshCount = 0;
  // Exporters may place all independently moving groups beneath a single Empty.
  const nested: THREE.Object3D[] = [];
  function findGroups(obj: THREE.Object3D) {
    if (obj.userData.part != null) {
      if (obj.parent !== scene) nested.push(obj);
      return;
    }
    obj.children.forEach(findGroups);
  }
  scene.children.forEach(findGroups);
  for (const group of nested) scene.attach(group);
  const children = [...scene.children];
  const sides = new Map<number, -1 | 1>();
  const conflicts = new Set<number>();
  const nonPanelGroups = new Set<number>();
  const spinePrefixes = caseDef.spine?.partPrefixes ?? [];

  for (const child of children) {
    if (child.name.startsWith('socket_') || child.name === MATE_NODE) continue;

    const partGroup = Number(child.userData?.part ?? 0);
    const metadata = upgradeLegacyGroup(caseDef, child.userData, child.name);
    const motion = normalizeCaseMotion(metadata, child.name);
    if (motion) child.userData = motion;
    if (Number.isSafeInteger(partGroup) && partGroup > 0 &&
        (motion?.panelRole === 'left' || motion?.panelRole === 'right')) {
      const dirX = motion.panelRole === 'left' ? -1 : 1;
      if (sides.has(partGroup) && sides.get(partGroup) !== dirX) conflicts.add(partGroup);
      sides.set(partGroup, dirX);
    } else if (motion?.panelRole) {
      nonPanelGroups.add(partGroup);
    }
    child.traverse((obj) => {
      if (obj instanceof THREE.Mesh) {
        meshCount++;
        const geom = obj.geometry;
        ensureBoxUVs(geom, 0.14, obj.scale);

        if (geom.index) {
          triCount += geom.index.count / 3;
        } else if (geom.attributes.position) {
          triCount += geom.attributes.position.count / 3;
        }
      }
    });

    // Blender-space `userData.travel` (mm) when authored, else the case-level group vector (Three axes, mm)
    let travelMeters: THREE.Vector3;
    if (motion) {
      travelMeters = blenderMmToThree(...motion.travel);
    } else {
      const f = caseDef.fallbackGroupTravelMm?.[partGroup] ?? [0, 0, 0];
      travelMeters = new THREE.Vector3(f[0] * 0.001, f[1] * 0.001, f[2] * 0.001);
    }

    const label = String(child.userData?.label ?? child.name);
    caseRoot.add(child);
    nodes.push({
      kind: 'case',
      object: child,
      basePosition: child.position.clone(),
      travelMeters,
      partGroup,
      label,
      vents: typeof child.userData?.vents === 'number' ? child.userData.vents : undefined,
      userHidden: false,
      spineFactor: spinePrefixes.some((pre) => label.startsWith(pre)) ? 1 : 0,
    });
  }
  // Keep specialized seed mechanisms and never cache a revision's groups on the shared registry.
  for (const group of conflicts) sides.delete(group);
  for (const group of nonPanelGroups) sides.delete(group);
  if (nodes.some(n => n.partGroup === 4 && n.object.userData.panelRole === 'shell')) {
    caseDef = { ...caseDef, liftOffShell: true, sidePanelLabel: '일체형 외피',
      sidePanelGroups: [{ group: 4, dirX: -1 }, { group: 5, dirX: 1 }] };
  } else if (sides.size && (!caseDef.sidePanelGroups.length || new Set(sides.values()).size === 2)) {
    const sidePanelGroups = Array.from(sides, ([group, dirX]) => ({ group, dirX }));
    caseDef = { ...caseDef, sidePanelGroups, liftOffShell: false };
  }
  return { nodes, triCount, meshCount, caseDef };
}

export function measureCaseBounds(nodes: readonly TrackedNode[]): THREE.Box3 {
  const caseBox = new THREE.Box3();
  for (const node of nodes) {
    caseBox.expandByObject(node.object);
  }
  return caseBox;
}

/** A merged static-mesh draw that stands in for `sources` while `anchor` moves rigidly. */
export interface CaseBatch {
  batch: THREE.Mesh;
  sources: THREE.Mesh[];
  anchor: TrackedNode;
}

/** Merges static case meshes that share the same motion into batches (substituted only while rasterizing). */
export function batchCaseNodes(caseRoot: THREE.Object3D, nodes: readonly TrackedNode[]): CaseBatch[] {
  const batches: CaseBatch[] = [];
  const tracked = new Map(nodes.map(n => [n.object, n]));
  batchStaticMeshes(caseRoot, {
    motionKey: child => {
      const n = tracked.get(child);
      // A modelled-in riser is swapped for the routed one on its own, so it must not hold up a whole batch.
      if (n && !isPlaceholderRiser(child)) return [n.partGroup, n.spineFactor, ...n.travelMeters.toArray()].join(',');
    },
    onBatch: (batch, sources) => {
      let part: THREE.Object3D = sources[0];
      while (part.parent !== caseRoot) part = part.parent!;
      batches.push({ batch, sources, anchor: tracked.get(part)! });
    },
  });
  return batches;
}

/**
 * Swaps fully visible source meshes for their merged batch (offset by the anchor's current motion) and appends the
 * substituted entries to `active`. Rasterization only: picking, snapshots and layout keep seeing authored nodes.
 */
export function substituteCaseBatches(caseRoot: THREE.Object3D, batches: readonly CaseBatch[], active: CaseBatch[]): void {
  for (const entry of batches) {
    const { batch, sources, anchor } = entry;
    if (!sources.every(m => {
      for (let n: THREE.Object3D | null = m; n !== caseRoot; n = n.parent) {
        if (!n?.visible) return false;
      }
      return true;
    })) continue;
    batch.position.subVectors(anchor.object.position, anchor.basePosition);
    caseRoot.add(batch);
    sources.forEach(m => { m.visible = false; });
    active.push(entry);
  }
}

/** Undoes `substituteCaseBatches`. */
export function restoreCaseBatches(active: readonly CaseBatch[]): void {
  for (const { batch, sources } of active) {
    batch.removeFromParent();
    sources.forEach(m => { m.visible = true; });
  }
}

/** Disposes batched geometry plus every case node (shared engine textures are preserved). */
export function disposeCaseNodes(
  batches: readonly CaseBatch[],
  nodes: readonly TrackedNode[],
  caseMaterials: CaseMaterials | null,
  sharedEngineTextures: ReadonlySet<THREE.Texture>,
): void {
  for (const { batch } of batches) batch.geometry.dispose();
  const retiredCase = new THREE.Group();
  for (const node of nodes) retiredCase.add(node.object);
  disposeCaseModel(retiredCase, caseMaterials, sharedEngineTextures);
}
