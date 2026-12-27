import * as THREE from 'three';
import { buildAioCoolantTubes, resolveAioTubeLengthMm } from './aioBuilder';
import { disposeObject3D } from '../core/disposeThree';
import { countTriangles } from '../core/geometryUtils';
import { CATEGORY_SOCKET_PREFIX, categoryOfSocket } from './matingSystem';
import { buildPowerCables, caseLocalGeometryBounds, collectCableObstacles, type PowerCableSceneContext } from './powerCables';
import type { MountedHardwareEntry, TrackedNode } from '../core/engineInternals';
import type { BuildSelection, HardwareCatalogItem, SocketId, StudioConfig } from '../domain/types';

/** Removes and disposes every child of `root` (shared engine textures are preserved). */
export function disposeChildren(root: THREE.Object3D, sharedTextures: ReadonlySet<THREE.Texture> | undefined): void {
  while (root.children.length > 0) {
    const child = root.children[0];
    root.remove(child);
    disposeObject3D(child, sharedTextures);
  }
}

/**
 * Builds the cable routing context: the closed-case interior envelope (panels slid shut, spine settled) and the
 * mounted hardware keyed by category (duplicates keyed by socket), plus the derived obstacle set.
 */
export function buildCableSceneContext(
  caseRoot: THREE.Object3D,
  caseNodes: readonly TrackedNode[],
  spineDeltaX: number,
  mountedHardware: ReadonlyMap<SocketId, MountedHardwareEntry>,
): PowerCableSceneContext {
  caseRoot.updateMatrixWorld(true);
  const inverse = caseRoot.matrixWorld.clone().invert();
  const caseBox = new THREE.Box3();
  for (const node of caseNodes) {
    const box = caseLocalGeometryBounds(node.object, inverse);
    if (box.isEmpty()) continue;
    // Keep the routing envelope in the closed case when the panels slide open.
    const settled = node.basePosition.clone();
    if (node.spineFactor) settled.x += spineDeltaX * node.spineFactor;
    caseBox.union(box.translate(settled.sub(node.object.position)));
  }
  caseBox.expandByScalar(-0.006);
  const hardware = new Map<string, THREE.Object3D>();
  for (const [socket, { group }] of mountedHardware) {
    const key = categoryOfSocket(socket) ?? socket;
    hardware.set(hardware.has(key) ? socket : key, group);
  }
  const context: PowerCableSceneContext = { caseRoot, caseBox, mountedHardware: hardware };
  context.obstacles = collectCableObstacles(context);
  return context;
}

export function buildPowerCableGroup(
  selection: BuildSelection,
  cableStyle: StudioConfig['cableStyle'],
  context: PowerCableSceneContext,
): THREE.Group {
  return buildPowerCables(selection, cableStyle, undefined, undefined, 0, context);
}

/**
 * Builds the AIO coolant tubes for `cooler` and records their routes on `context.previous` so power cables avoid
 * them. Returns null when nothing was routed.
 */
export function buildAioTubeGroup(
  context: PowerCableSceneContext,
  cooler: HardwareCatalogItem | null,
  cableStyle: StudioConfig['cableStyle'],
  sleeveTexture: THREE.CanvasTexture,
): THREE.Group | null {
  const isWhiteAio = Boolean(
    cooler && (cooler.id.includes('white') || cooler.name.toLowerCase().includes('white'))
  );
  const targetTubeLengthM = resolveAioTubeLengthMm(cooler) * 0.001;
  const tubes = buildAioCoolantTubes(context, cableStyle, sleeveTexture, isWhiteAio, targetTubeLengthM);
  context.previous = tubes.children.flatMap(child => child.userData.route ? [child.userData.route] : []);
  return tubes.children.length ? tubes : null;
}

/**
 * The two Trident Z5 contact strips (135,936 triangles) sit inside the B850-I slots: collected so the airflow
 * renderer can hide them when assembled. Empty for exploded views and all other combinations.
 */
export function collectHiddenDimmContacts(
  mountedHardware: ReadonlyMap<SocketId, MountedHardwareEntry>,
  out: THREE.Object3D[],
): void {
  out.length = 0;
  const board = [...mountedHardware].find(([id]) => id.startsWith(CATEGORY_SOCKET_PREFIX.mobo))?.[1];
  if (board?.group.name !== 'glb_rog-b850i') return;
  for (const [socketId, { group: ram }] of mountedHardware) {
    if (!socketId.startsWith(CATEGORY_SOCKET_PREFIX.ram) || ram.name !== 'glb_trident-z5-rgb') continue;
    ram.traverse(obj => {
      if (obj.visible && obj.name.endsWith('__288_contacts')) {
        out.push(obj);
      }
    });
  }
}

/** Triangles of mounted hardware (+ adapter plates) and, when present, cables and AIO tubes. */
export function countHardwareTriangles(
  mountedHardware: ReadonlyMap<SocketId, MountedHardwareEntry>,
  cableRoot: THREE.Object3D | null,
  aioTubeRoot: THREE.Object3D,
): number {
  let hwTris = 0;
  for (const entry of mountedHardware.values()) {
    hwTris += countTriangles(entry.plate ?? entry.group).triangles;
  }
  if (cableRoot && cableRoot.children.length > 0) {
    hwTris += countTriangles(cableRoot).triangles;
  }
  if (aioTubeRoot.children.length > 0) {
    hwTris += countTriangles(aioTubeRoot).triangles;
  }
  return hwTris;
}
