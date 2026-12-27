import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import type { AluminumGrainSet } from '../../src/engine/core/engineInternals';
import type { MountedHardwareEntry, MountMeta, PlannedMount, TrackedNode } from '../../src/engine/core/engineInternals';
import { buildCableSceneContext } from '../../src/engine/assembly/cableAssembly';
import type { PowerCableSceneContext } from '../../src/engine/assembly/cableRouter3D';
import {
  glbUrlOf, loadPooledHardwareGlb, mountAvailable, planMounts, type HardwareGlbLoader, type HardwareMountHost,
} from '../../src/engine/assembly/hardwareMounter';
import { extractSocketFrames } from '../../src/engine/assembly/matingSystem';
import { initSocketAnchors, setBoardFrames, syncSocketAnchors, type SocketAnchorHost } from '../../src/engine/assembly/socketManager';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { BuildSelection, CaseId, MountOptions } from '../../src/engine/domain/types';
import { loadModel } from './datum-scene';

/**
 * A build mounted by the engine's own code: GLB preparation (with its mesh batching), planner, socket anchors,
 * seating and cable context. Only the fetch of the files is replaced.
 */
export interface ProductionBuild {
  caseRoot: THREE.Group;
  plan: ReturnType<typeof planMounts>;
  host: HardwareMountHost & SocketAnchorHost;
  context: PowerCableSceneContext;
}

const pool = new Map<string, THREE.Group>();
const pending = new Map<string, Promise<THREE.Group>>();
const grain = { map: new THREE.Texture(), bumpMap: new THREE.Texture(), roughnessMap: new THREE.Texture() };
const glbLoader: HardwareGlbLoader = {
  gltfLoader: new GLTFLoader().setMeshoptDecoder(MeshoptDecoder),
  glbHardwarePool: pool,
  glbLoadingPromises: pending,
  aluGrain: grain as unknown as AluminumGrainSet,
  sharedEngineTextures: new Set(),
  disposed: false,
};

async function load(mount: PlannedMount, url: string, isAioRadiator: boolean): Promise<void> {
  const network = globalThis.fetch;
  globalThis.fetch = (async (file: string) => new Response(readFileSync('public' + String(file).replace(/^.*(?=\/models\/)/, '')))) as typeof fetch;
  try {
    await loadPooledHardwareGlb(glbLoader, mount.item, { urlOverride: url, isAioRadiator });
  } finally {
    globalThis.fetch = network;
  }
}

const nothing: BuildSelection = { mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null };

export async function mountProduction(
  /** A case of the registry, or a case model built by the test. */
  chassis: CaseId | THREE.Group,
  selection: Partial<BuildSelection>,
  options: Partial<MountOptions> = {},
): Promise<ProductionBuild> {
  const caseRoot = typeof chassis === 'string' ? await loadModel(getCaseDefinition(chassis).glbUrl) : chassis;
  caseRoot.updateMatrixWorld(true);
  const caseNodes = caseRoot.children.map((object) => (
    { object, label: object.name, basePosition: object.position.clone(), spineFactor: 0 } as unknown as TrackedNode));
  const socketRoot = new THREE.Group();
  const mountOptions = { ...DEFAULT_STUDIO_CONFIG.mountOptions, ...options };
  const host: ProductionBuild['host'] = {
    sockets: new Map(),
    socketRoot,
    caseNodes: [],
    caseSocketFrames: new Map(),
    boardSocketFrames: new Map(),
    mountedHardware: new Map<string, MountedHardwareEntry>(),
    mountMeta: new Map<string, MountMeta>(),
    glbHardwarePool: pool,
    mountOptions,
    currentSpineDeltaX: 0,
    rgbEnabled: false,
    partFinishes: {},
    fanTopItem: null,
    sharedEngineTextures: undefined,
    sandboxPreview: null,
    layoutDirty: false,
    refreshSocketOverlay: () => undefined,
    setBoardFrames: (board) => setBoardFrames(host, board),
    syncSocketAnchors: () => syncSocketAnchors(host),
  };
  initSocketAnchors(host, extractSocketFrames(caseRoot));
  const plan = planMounts({ ...nothing, ...selection }, host.sockets, host.caseSocketFrames, mountOptions, 'Test case');
  for (const mount of plan.mounts) {
    const url = glbUrlOf(mount);
    if (url) await load(mount, url, mount.isAioRadiator);
    if (mount.adapter) await load(mount, mount.adapter.glbUrl, false);
  }
  // Every build gets its own copies, as if it were the only one on screen.
  Object.assign(host, { glbHardwarePool: new Map([...pool].map(([url, group]) => [url, group.clone(true)])) });
  caseRoot.add(socketRoot);
  mountAvailable(host, plan.mounts, new Set());
  caseRoot.updateMatrixWorld(true);
  return { caseRoot, plan, host, context: buildCableSceneContext(caseRoot, caseNodes, 0, host.mountedHardware) };
}
