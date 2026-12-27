import * as THREE from 'three';
import { buildAioCoolantTubes, resolveAioTubeLengthMm } from './aioBuilder';
import { disposeObject3D } from '../core/disposeThree';
import { countTriangles } from '../core/geometryUtils';
import { CATEGORY_SOCKET_PREFIX, categoryOfSocket } from './matingSystem';
import { buildAuxCables } from './auxCables';
import { mergeParts } from './cableConnectors';
import { createCableMaterials, disposeUnusedCableMaterials } from './cableStyles';
import { buildRiserCable } from './riserCableBuilder';
import { buildPowerCables, caseLocalGeometryBounds, collectCableObstacles, type PowerCableSceneContext } from './powerCables';
import type { MountedHardwareEntry, TrackedNode } from '../core/engineInternals';
import type { BuildSelection, CableDensity, HardwareCatalogItem, SocketId, StudioConfig } from '../domain/types';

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

export interface CableAssemblyInput {
  selection: BuildSelection;
  cableStyle: StudioConfig['cableStyle'];
  density: CableDensity;
  context: PowerCableSceneContext;
  mountedHardware: ReadonlyMap<SocketId, MountedHardwareEntry>;
  caseParts?: readonly THREE.Object3D[];
  /** Hardware is still loading: lay the main power leads only and leave the rest for the settled build. */
  preview?: boolean;
}

/**
 * Routes every in-case cable for the density level and merges the result to one mesh per material.
 * `userData.leads` lists what was built, `userData.replaced` the modelled-in placeholder parts it stands in for.
 */
export function buildInternalCables({
  selection, cableStyle, density, context, mountedHardware, caseParts = [], preview = false,
}: CableAssemblyInput): THREE.Group {
  const root = new THREE.Group();
  root.name = 'cable_assembly';
  if (density === 'off') return root;
  const materials = createCableMaterials(cableStyle);
  const built = new THREE.Group();
  const omitted: string[] = [];

  // The riser has a single plane to fold in; every other cable can go around it.
  const card = context.mountedHardware.get('gpu');
  const gpuPlate = [...mountedHardware.values()].find(entry => entry.group === card)?.plate;
  const riser = preview ? null : buildRiserCable({ context, gpuPlate, caseParts }, materials);
  const scene = riser
    ? { ...context, obstacles: [...(context.obstacles ?? collectCableObstacles(context)), ...riser.obstacles] }
    : context;
  if (riser) built.add(riser.group);
  const power = buildPowerCables(selection, cableStyle, undefined, undefined, 0, scene, preview ? 'essential' : density, materials);
  for (const lead of [...power.children]) built.add(lead);
  if (density === 'full' && !preview) {
    const mounted = new Map([...mountedHardware].map(([socket, entry]) => [socket, entry.group]));
    const aux = buildAuxCables({
      context: scene,
      mounted,
      caseParts,
      obstacles: power.userData.obstacles ?? scene.obstacles ?? [],
      previous: power.userData.routes ?? scene.previous ?? [],
    }, materials);
    for (const lead of [...aux.group.children]) built.add(lead);
    omitted.push(...aux.omitted);
  }
  root.userData.leads = built.children.map(child => child.name);
  root.userData.omitted = omitted;
  root.userData.replaced = riser?.replaced ?? [];
  mergeByMaterial(built, root);
  disposeUnusedCableMaterials(materials, root);
  return root;
}

/** Bakes every mesh under `source` into one shadow-casting mesh per material on `target`, freeing the originals. */
export function mergeByMaterial(source: THREE.Object3D, target: THREE.Object3D): void {
  source.updateMatrixWorld(true);
  const batches = new Map<THREE.Material, THREE.BufferGeometry[]>();
  source.traverse(node => {
    if (!(node instanceof THREE.Mesh)) return;
    const material = node.material as THREE.Material;
    // copy(), not clone(): parametric geometries rebuild themselves from constructor arguments.
    const part = new THREE.BufferGeometry().copy(node.geometry).applyMatrix4(node.matrixWorld);
    node.geometry.dispose();
    batches.set(material, [...(batches.get(material) ?? []), part]);
  });
  for (const [material, parts] of batches) {
    const mesh = new THREE.Mesh(mergeParts(parts), material);
    mesh.name = `cables_${target.children.length}`;
    mesh.castShadow = mesh.receiveShadow = true;
    target.add(mesh);
  }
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
  if (mountedHardware.get('socket_mobo_itx')?.group.name !== 'glb_rog-b850i') return;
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
  externalCableRoot: THREE.Object3D | null = null,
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
  if (externalCableRoot) hwTris += countTriangles(externalCableRoot).triangles;
  return hwTris;
}
