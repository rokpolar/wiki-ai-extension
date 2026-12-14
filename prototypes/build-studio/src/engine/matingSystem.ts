import * as THREE from 'three';
import type { SocketId } from './types';

export type MatePointId =
  | 'case:mobo_standoffs'
  | 'case:sfx_psu_mount'
  | 'case:fan_top_1'
  | 'case:fan_front_1'
  | 'case:fan_rear_1'
  | 'case:fan_rear_2'
  | 'mobo:am5_cpu'
  | 'mobo:ddr5_slots'
  | 'mobo:pcie_x16';

export interface LocalConnectorDef {
  id: MatePointId;
  label: string;
  /** Position in parent component's local GLB coordinates (meters) */
  localPosition: [number, number, number];
}

export interface MateSolveResult {
  worldPosition: THREE.Vector3;
  worldQuaternion: THREE.Quaternion;
}

/**
 * Explicit mating connectors exposed by ASUS ROG STRIX B850-I (B850-I.glb local space, meters).
 * Derived directly from measured Three.js node bounds:
 * - 06__AM5_load_plate top:  [3.0, 8.0, -13.0] mm
 * - 09/10__DDR5_A/B seated:  [56.0, 4.5, -10.5] mm
 * - 11__PCIe_50_x16 center:  [3.5, 7.0, 74.0] mm
 */
export const B850I_MATE_POINTS: Record<
  'mobo:am5_cpu' | 'mobo:ddr5_slots' | 'mobo:pcie_x16',
  LocalConnectorDef
> = {
  'mobo:am5_cpu': {
    id: 'mobo:am5_cpu',
    label: 'AM5 CPU 소켓',
    localPosition: [0.003, 0.008, -0.013],
  },
  'mobo:ddr5_slots': {
    id: 'mobo:ddr5_slots',
    label: 'DDR5 DIMM 슬롯',
    localPosition: [0.056, 0.0045, -0.0105],
  },
  'mobo:pcie_x16': {
    id: 'mobo:pcie_x16',
    label: 'PCIe 5.0 x16 슬롯',
    localPosition: [0.0035, 0.007, 0.074],
  },
};

/** Maps each hardware socket to its logical mating point */
export const SOCKET_TO_MATE_ID: Record<SocketId, MatePointId> = {
  socket_mobo_itx: 'case:mobo_standoffs',
  socket_ram_ddr5: 'mobo:ddr5_slots',
  socket_cooler_cpu: 'mobo:am5_cpu',
  socket_gpu_pcie: 'mobo:pcie_x16',
  socket_psu_sfx: 'case:sfx_psu_mount',
  socket_fan_top_1: 'case:fan_top_1',
  socket_fan_front_1: 'case:fan_front_1',
  socket_fan_rear_1: 'case:fan_rear_1',
  socket_fan_rear_2: 'case:fan_rear_2',
};

/** Build a proper right-handed quaternion from orthonormal basis columns [X, Y, Z] */
export function basisToQuaternion(
  basis: [[number, number, number], [number, number, number], [number, number, number]]
): THREE.Quaternion {
  const [bx, by, bz] = basis;
  const mat4 = new THREE.Matrix4().makeBasis(
    new THREE.Vector3(...bx),
    new THREE.Vector3(...by),
    new THREE.Vector3(...bz)
  );
  return new THREE.Quaternion().setFromRotationMatrix(mat4);
}

/**
 * Given a motherboard's world position and orientation, computes the exact world-space
 * coordinates of its AM5, DDR5, and PCIe x16 mating slots.
 */
export function computeMoboMateWorldPositions(
  moboWorldPos: THREE.Vector3,
  moboWorldQuat: THREE.Quaternion
): Map<MatePointId, THREE.Vector3> {
  const out = new Map<MatePointId, THREE.Vector3>();
  for (const def of Object.values(B850I_MATE_POINTS)) {
    const worldPos = new THREE.Vector3(...def.localPosition)
      .applyQuaternion(moboWorldQuat)
      .add(moboWorldPos);
    out.set(def.id, worldPos);
  }
  return out;
}

/**
 * Solves the child component's local offset inside a socket centered at the parent mate point,
 * so that `childPlugLocal` (in child's native GLB space) lands on `0,0,0` of the mate point
 * after `childQuat` is applied:
 *   R_child * plugLocal + childOffset = 0  =>  childOffset = -(R_child * plugLocal)
 */
export function solvePlugOffset(
  plugLocalMeters: [number, number, number],
  childQuat: THREE.Quaternion,
  extraOffsetMeters: [number, number, number] = [0, 0, 0]
): THREE.Vector3 {
  return new THREE.Vector3(...plugLocalMeters)
    .applyQuaternion(childQuat)
    .negate()
    .add(new THREE.Vector3(...extraOffsetMeters));
}

/**
 * Converts a mirrored GPU GLB (where Y was left-handed in source export) to true ATX
 * horizontal chirality (exhaust backplate +Y UP, intake fans -Y DOWN, Display I/O -X,
 * PCIe edge -Z, GEFORCE RTX +Z) by baking a clean Y-mirror into non-text geometries
 * with reversed triangle winding so normals and FrontSide culling stay 100% physically valid
 * while keeping side/backplate branding logos legible and upright.
 */
export function normalizeGpuHorizontalChirality(root: THREE.Object3D): void {
  if (root.userData._gpuChiralityNormalized) return;
  root.userData._gpuChiralityNormalized = true;
  root.updateMatrixWorld(true);
  const replacedGeometries = new Set<THREE.BufferGeometry>();

  root.traverse((obj) => {
    const isText = /^text/i.test(obj.name);
    if (isText) {
      // Keep text geometry un-mirrored so "GEFORCE RTX" reads left-to-right & right-side-up!
      obj.position.y = -obj.position.y;
      if (obj.name === 'Text' || obj.name === 'Text001' || obj.name === 'Text.001') {
        // Flip top/bottom face inlay texts around X so they face outward after Y mirror
        obj.rotation.x += Math.PI;
      }
      return;
    }

    if (obj !== root) {
      obj.position.y = -obj.position.y;
      obj.quaternion.set(
        -obj.quaternion.x,
        obj.quaternion.y,
        -obj.quaternion.z,
        obj.quaternion.w
      );
    }

    if (obj instanceof THREE.Mesh) {
      if (obj.userData._yMirrored) return;
      const oldGeo = obj.geometry;
      const geo = oldGeo.clone();
      replacedGeometries.add(oldGeo);
      obj.geometry = geo;
      obj.userData._yMirrored = true;

      const pos = geo.attributes.position;
      if (pos) {
        for (let i = 0; i < pos.count; i++) {
          pos.setY(i, -pos.getY(i));
        }
        pos.needsUpdate = true;
      }

      const norm = geo.attributes.normal;
      if (norm) {
        for (let i = 0; i < norm.count; i++) {
          norm.setY(i, -norm.getY(i));
        }
        norm.needsUpdate = true;
      }

      // Reverse triangle winding so FrontSide culling & shadow maps stay 100% valid
      if (geo.index) {
        const arr = geo.index.array as Uint16Array | Uint32Array;
        for (let i = 0; i < arr.length; i += 3) {
          const tmp = arr[i + 1];
          arr[i + 1] = arr[i + 2];
          arr[i + 2] = tmp;
        }
        geo.index.needsUpdate = true;
      } else if (pos) {
        for (let i = 0; i < pos.count; i += 3) {
          for (const attrName of Object.keys(geo.attributes)) {
            const attr = geo.attributes[attrName];
            const itemSize = attr.itemSize;
            for (let k = 0; k < itemSize; k++) {
              const a = attr.array[(i + 1) * itemSize + k];
              const b = attr.array[(i + 2) * itemSize + k];
              attr.array[(i + 1) * itemSize + k] = b;
              attr.array[(i + 2) * itemSize + k] = a;
            }
            attr.needsUpdate = true;
          }
        }
      }

      geo.computeBoundingBox();
      geo.computeBoundingSphere();
    }
  });

  for (const oldGeo of replacedGeometries) {
    oldGeo.dispose();
  }
}

/**
 * Builds clean glowing 3D connector markers at each active mating point (AM5, DDR5, PCIe x16, etc.)
 * so users can visually inspect exact part-to-part seating alignment.
 */
export function buildMatePointMarkers(
  positions: Map<MatePointId, THREE.Vector3>
): THREE.Group {
  const root = new THREE.Group();
  root.name = 'mate_point_markers';

  const moboMat = new THREE.MeshBasicMaterial({
    color: '#22d3ee',
    toneMapped: false,
    fog: false,
    depthTest: false,
    transparent: true,
    opacity: 0.92,
  });
  const caseMat = new THREE.MeshBasicMaterial({
    color: '#4ade80',
    toneMapped: false,
    fog: false,
    depthTest: false,
    transparent: true,
    opacity: 0.85,
  });

  const sphereGeo = new THREE.SphereGeometry(0.005, 16, 12);
  const ringGeo = new THREE.TorusGeometry(0.01, 0.0014, 10, 24);

  for (const [id, pos] of positions.entries()) {
    const isMoboMate = id.startsWith('mobo:');
    const mat = isMoboMate ? moboMat : caseMat;
    const marker = new THREE.Group();
    marker.position.copy(pos);

    const dot = new THREE.Mesh(sphereGeo, mat);
    dot.renderOrder = 999;
    const ring = new THREE.Mesh(ringGeo, mat);
    ring.rotation.y = Math.PI / 2;
    ring.renderOrder = 999;

    marker.add(dot, ring);
    root.add(marker);
  }

  return root;
}
