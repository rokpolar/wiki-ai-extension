import * as THREE from 'three';
import { loadModel, mountBuild } from './datum-scene';
import { buildInternalCables } from '../../src/engine/assembly/cableAssembly';
import { collectCableObstacles, type PowerCableSceneContext } from '../../src/engine/assembly/cableRouter3D';
import { getCaseDefinition, getSpineDeltaX } from '../../src/engine/domain/caseRegistry';
import { DARK_GAMING_PROP_SPECS, DAYLIGHT_DESK_PROP_SPECS } from '../../src/engine/rendering/studioRooms';
import type { BuildSelection, CableDensity, CableStyleId, CaseId, SocketId, SpineSlotMode } from '../../src/engine/domain/types';
import type { MountedHardwareEntry } from '../../src/engine/core/engineInternals';

export interface CableScene {
  caseId: CaseId;
  selection: BuildSelection;
  context: PowerCableSceneContext;
  caseParts: THREE.Object3D[];
  mounted: Map<SocketId, MountedHardwareEntry>;
  gpuPlate?: THREE.Object3D;
}

/** Real GLBs mounted the way the engine does it, including the FormD T1 spine offset of chassis parts. */
export async function cableScene(
  caseId: CaseId,
  { spine = 3, vertical = false, selection = {} }: { spine?: SpineSlotMode; vertical?: boolean; selection?: Partial<BuildSelection> } = {},
): Promise<CableScene> {
  const def = getCaseDefinition(caseId);
  const chosen = { ...def.defaultSelection, ...selection } as BuildSelection;
  const build = await mountBuild(caseId, chosen, spine);
  let gpuPlate: THREE.Object3D | undefined;
  if (vertical) {
    gpuPlate = await loadModel('/models/Vertical-GPU-Riser.glb');
    build.anchors.get('socket_gpu_vertical')!.add(gpuPlate);
    gpuPlate.getObjectByName('socket_gpu_pcie')!.add(build.mounted.get('socket_gpu_pcie')!);
  }
  const anchors = new Set<THREE.Object3D>(build.anchors.values());
  const caseParts = build.caseRoot.children.filter(child => !anchors.has(child));
  if (def.spine) {
    const shift = getSpineDeltaX(caseId, spine);
    for (const part of caseParts) {
      const label = String(part.userData.label ?? part.name);
      if (def.spine.partPrefixes.some(prefix => label.startsWith(prefix))) part.position.x += shift;
    }
  }
  build.caseRoot.updateMatrixWorld(true);

  const hardware = new Map<string, THREE.Object3D>(build.byCategory);
  for (const [socket, part] of build.mounted) if (![...hardware.values()].includes(part)) hardware.set(socket, part);
  const context: PowerCableSceneContext = { caseRoot: build.caseRoot, caseBox: build.caseBox, mountedHardware: hardware };
  context.obstacles = collectCableObstacles(context);
  const gpu = hardware.get('gpu');
  const mounted = new Map([...build.mounted].map(([socket, group]) =>
    [socket as SocketId, { group, pooled: true, ...(group === gpu && gpuPlate ? { plate: gpuPlate } : {}) } as MountedHardwareEntry]));
  return { caseId, selection: chosen, context, caseParts, mounted, gpuPlate };
}

export function assemble(scene: CableScene, density: CableDensity, cableStyle: CableStyleId = 'carbon-black', preview = false): THREE.Group {
  return buildInternalCables({
    selection: scene.selection, cableStyle, density, context: scene.context,
    mountedHardware: scene.mounted, caseParts: scene.caseParts, preview,
  });
}

export function meshesOf(root: THREE.Object3D): THREE.Mesh[] {
  const meshes: THREE.Mesh[] = [];
  root.traverse(node => { if (node instanceof THREE.Mesh) meshes.push(node); });
  return meshes;
}

/** Desk, monitor and peripherals of a desk preset at their placements, in desk coordinates. */
export async function loadDeskProps(preset: 'dark-gaming' | 'daylight-desk'): Promise<THREE.Group> {
  const root = new THREE.Group();
  for (const spec of preset === 'dark-gaming' ? DARK_GAMING_PROP_SPECS : DAYLIGHT_DESK_PROP_SPECS) {
    const prop = await loadModel(spec.url.split('?')[0]);
    prop.position.set(...spec.position);
    prop.rotation.y = spec.rotationY ?? 0;
    root.add(prop);
  }
  root.updateMatrixWorld(true);
  return root;
}
