import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { vi } from 'vitest';
import { getCaseDefinition, getSpineDeltaX } from '../../src/engine/domain/caseRegistry';
import { getCatalogItem } from '../../src/engine/domain/hardwareCatalog';
import {
  CATEGORY_SOCKET_PREFIX,
  MOUNT_INTERFACES,
  RAD_SOCKET_PREFIX,
  composeChildFrame,
  deriveMountInterface,
  extractSocketFrames,
  matchSockets,
  mountToSocket,
  type SocketFrame,
} from '../../src/engine/assembly/matingSystem';
import type { BuildSelection, CaseId, PartCategory, SpineSlotMode } from '../../src/engine/domain/types';

/**
 * Node-side mirror of the engine's datum-v2 mounting (case sockets + board sockets, interface matching, one
 * `mountToSocket()` per instance). Used by regression tests that load the real GLBs and check world AABBs.
 */

vi.stubGlobal('self', globalThis);
vi.stubGlobal('createImageBitmap', async () => ({ width: 1, height: 1 }));
if (!globalThis.ProgressEvent) vi.stubGlobal('ProgressEvent', class {});

const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
const cache = new Map<string, Promise<THREE.Group>>();

export async function loadModel(url: string): Promise<THREE.Group> {
  let model = cache.get(url);
  if (!model) {
    const bytes = new Uint8Array(readFileSync('public' + url));
    model = loader.parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer, '')
      .then(({ scene }) => scene);
    cache.set(url, model);
  }
  return (await model).clone(true);
}

export interface MountedBuild {
  caseRoot: THREE.Group;
  caseBox: THREE.Box3;
  /** key = socket name the instance sits on */
  mounted: Map<string, THREE.Object3D>;
  /** mounted instances grouped by category (first instance wins for cable routing) */
  byCategory: Map<string, THREE.Object3D>;
  anchors: Map<string, THREE.Group>;
  unmounted: string[];
}

const emptySelection: BuildSelection = {
  mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null,
};

export async function mountBuild(
  caseId: CaseId,
  partial: Partial<BuildSelection>,
  spine: SpineSlotMode = 3.0,
): Promise<MountedBuild> {
  const def = getCaseDefinition(caseId);
  const selection = { ...emptySelection, ...partial };
  const caseRoot = await loadModel(def.glbUrl);
  caseRoot.updateMatrixWorld(true);
  const caseBox = new THREE.Box3().setFromObject(caseRoot, true).expandByScalar(-0.006);
  const caseFrames = extractSocketFrames(caseRoot);
  const delta = getSpineDeltaX(caseId, spine);

  const anchors = new Map<string, THREE.Group>();
  const frames = new Map<string, SocketFrame>(caseFrames);
  for (const [name, frame] of caseFrames) {
    const anchor = new THREE.Group();
    anchor.userData.rearFanDepthMm = frame.rearFanDepthMm;
    anchor.position.copy(frame.position);
    anchor.position.x += frame.spineFactor * delta;
    anchor.quaternion.copy(frame.quaternion);
    caseRoot.add(anchor);
    anchors.set(name, anchor);
  }

  const mounted = new Map<string, THREE.Object3D>();
  const byCategory = new Map<string, THREE.Object3D>();
  const unmounted: string[] = [];

  const mountOn = async (socketName: string, url: string, category: string) => {
    const anchor = anchors.get(socketName)!;
    const part = await loadModel(url);
    mountToSocket(anchor, part);
    mounted.set(socketName, part);
    if (!byCategory.has(category)) byCategory.set(category, part);
    return part;
  };

  const place = async (category: PartCategory, kind: PartCategory | 'rad', url: string | undefined, id: string | null,
    options: { prefix: string; limit?: number; iface: string }) => {
    if (!id) return;
    const item = getCatalogItem(id)!;
    const hosts = matchSockets(frames, options.prefix, options.iface).slice(0, options.limit ?? 1);
    if (hosts.length === 0) {
      unmounted.push(`${item.id}:${options.iface}`);
      return;
    }
    for (const host of hosts) await mountOn(host.name, url!, category);
    void kind;
  };

  const ifaceOf = (category: PartCategory, id: string | null) => {
    const item = getCatalogItem(id);
    if (!item) return '';
    return item.mountInterface ?? deriveMountInterface(
      category, item.formFactor ?? item.specs.formFactor, item.specs.fanSizeMm ?? item.specs.widthMm);
  };

  // Board first: its `socket_*` Empties become the CPU / DIMM / PCIe sockets (case sockets keep priority).
  await place('mobo', 'mobo', getCatalogItem(selection.mobo)?.glbUrl, selection.mobo, {
    prefix: CATEGORY_SOCKET_PREFIX.mobo, iface: ifaceOf('mobo', selection.mobo),
  });
  const board = mounted.get('socket_mobo_itx');
  const boardAnchor = anchors.get('socket_mobo_itx');
  if (board && boardAnchor) {
    board.updateWorldMatrix(true, true);
    const own = extractSocketFrames(board);
    for (const [name, frame] of own) {
      if (name === 'socket_mobo_itx' || caseFrames.has(name)) continue;
      frames.set(name, frame);
      const pose = composeChildFrame(boardAnchor.position, boardAnchor.quaternion, frame);
      const anchor = new THREE.Group();
      anchor.position.copy(pose.position);
      anchor.quaternion.copy(pose.quaternion);
      caseRoot.add(anchor);
      anchors.set(name, anchor);
    }
  }

  const cooler = getCatalogItem(selection.cooler);
  const aio = (cooler?.coolerStyle ?? cooler?.specs.coolerStyle) === 'aio';
  await place('ram', 'ram', getCatalogItem(selection.ram)?.glbUrl, selection.ram,
    { prefix: CATEGORY_SOCKET_PREFIX.ram, iface: ifaceOf('ram', selection.ram), limit: Infinity });
  await place('gpu', 'gpu', getCatalogItem(selection.gpu)?.glbUrl, selection.gpu,
    { prefix: CATEGORY_SOCKET_PREFIX.gpu, iface: ifaceOf('gpu', selection.gpu) });
  await place('psu', 'psu', getCatalogItem(selection.psu)?.glbUrl, selection.psu,
    { prefix: CATEGORY_SOCKET_PREFIX.psu, iface: ifaceOf('psu', selection.psu) });
  await place('cooler', 'cooler', cooler?.glbUrl, selection.cooler,
    { prefix: CATEGORY_SOCKET_PREFIX.cooler, iface: ifaceOf('cooler', selection.cooler) });
  if (aio && cooler?.radiatorGlbUrl) {
    await place('cooler', 'rad', cooler.radiatorGlbUrl, selection.cooler,
      { prefix: RAD_SOCKET_PREFIX, iface: MOUNT_INTERFACES.rad });
  }
  if (!aio) {
    await place('fan_top', 'fan_top', getCatalogItem(selection.fan_top)?.glbUrl, selection.fan_top,
      { prefix: CATEGORY_SOCKET_PREFIX.fan_top, iface: ifaceOf('fan_top', selection.fan_top), limit: Infinity });
  }
  await place('fan_rear', 'fan_rear', getCatalogItem(selection.fan_rear)?.glbUrl, selection.fan_rear,
    { prefix: CATEGORY_SOCKET_PREFIX.fan_rear, iface: ifaceOf('fan_rear', selection.fan_rear) });

  caseRoot.updateMatrixWorld(true);
  return { caseRoot, caseBox, mounted, byCategory, anchors, unmounted };
}

/** World-space AABB of one mounted instance, in millimetres. */
export function worldBoxMm(object: THREE.Object3D): THREE.Box3 {
  object.updateWorldMatrix(true, true);
  const box = new THREE.Box3().setFromObject(object, true);
  return new THREE.Box3(box.min.clone().multiplyScalar(1000), box.max.clone().multiplyScalar(1000));
}

/** Overlap depth (mm) along the least-penetrating axis; 0 when the boxes only touch or are apart. */
export function overlapMm(a: THREE.Box3, b: THREE.Box3): number {
  const dx = Math.min(a.max.x, b.max.x) - Math.max(a.min.x, b.min.x);
  const dy = Math.min(a.max.y, b.max.y) - Math.max(a.min.y, b.min.y);
  const dz = Math.min(a.max.z, b.max.z) - Math.max(a.min.z, b.min.z);
  if (dx <= 0 || dy <= 0 || dz <= 0) return 0;
  return Math.min(dx, dy, dz);
}

export function worldPositionMm(object: THREE.Object3D): THREE.Vector3 {
  object.updateWorldMatrix(true, false);
  return new THREE.Vector3().setFromMatrixPosition(object.matrixWorld).multiplyScalar(1000);
}
