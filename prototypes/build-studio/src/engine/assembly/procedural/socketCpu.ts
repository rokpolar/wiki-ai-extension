import * as THREE from 'three';
import type { SocketFrame } from '../matingSystem';
import { stdMat } from './materials';

export type CpuSocketType = 'AM5' | 'LGA1700' | 'LGA1851';

export const SOCKET_CPU_SPEC = {
  AM5: { widthMm: 40, depthMm: 40, pcbMm: 1.2, ihsMm: 3.2 },
  LGA1700: { widthMm: 37.5, depthMm: 45, pcbMm: 1.2, ihsMm: 3.0 },
  LGA1851: { widthMm: 37.5, depthMm: 45, pcbMm: 1.2, ihsMm: 3.0 },
} as const;

export function socketCpuHeightM(socketType: CpuSocketType): number {
  const spec = SOCKET_CPU_SPEC[socketType];
  return (spec.pcbMm + spec.ihsMm) * 0.001;
}

export interface CpuSocketHost {
  name?: string;
  subtitle?: string;
  specs?: { socket?: string };
}

/** Motherboard socket text wins over the AM5 default. LGA1851 is tested before LGA1700. */
export function inferCpuSocketType(item: CpuSocketHost | null | undefined): CpuSocketType {
  const blob = `${item?.specs?.socket ?? ''} ${item?.name ?? ''} ${item?.subtitle ?? ''}`.toUpperCase();
  if (blob.includes('LGA1851')) return 'LGA1851';
  if (blob.includes('LGA1700')) return 'LGA1700';
  return 'AM5';
}

export function etchTexture(label: string): THREE.CanvasTexture | null {
  if (typeof document === 'undefined') return null;
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.clearRect(0, 0, 256, 256);
  ctx.strokeStyle = 'rgba(28, 32, 36, 0.9)';
  ctx.lineWidth = 4;
  ctx.strokeRect(36, 78, 184, 100);
  ctx.fillStyle = 'rgba(24, 28, 32, 0.92)';
  ctx.font = '600 40px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(label, 128, 128);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

/** Notched octagon — the AM5 heatspreader silhouette, centred, in the XY plane (metres). */
export function am5IhsShape(): THREE.Shape {
  const s = 0.018;
  const c = 0.0045;
  const nw = 0.0028;
  const nd = 0.0015;
  const pts: Array<[number, number]> = [
    [-s + c, -s], [-nw, -s], [-nw, -s + nd], [nw, -s + nd], [nw, -s], [s - c, -s],
    [s, -s + c], [s, -nw], [s - nd, -nw], [s - nd, nw], [s, nw], [s, s - c],
    [s - c, s], [nw, s], [nw, s - nd], [-nw, s - nd], [-nw, s], [-s + c, s],
    [-s, s - c], [-s, nw], [-s + nd, nw], [-s + nd, -nw], [-s, -nw], [-s, -s + c],
  ];
  const shape = new THREE.Shape();
  shape.moveTo(pts[0][0], pts[0][1]);
  for (const [x, y] of pts.slice(1)) shape.lineTo(x, y);
  shape.closePath();
  return shape;
}

/**
 * Representative socket CPU. Origin is the bottom contact face; the package grows in +Y
 * so the IHS top meets `socket_cooler_cpu` when the group is seated {@link socketCpuHeightM} below it.
 */
export function createSocketCpuMesh(socketType: CpuSocketType = 'AM5'): THREE.Group {
  const spec = SOCKET_CPU_SPEC[socketType];
  const pcbH = spec.pcbMm * 0.001;
  const ihsH = spec.ihsMm * 0.001;
  const group = new THREE.Group();
  group.name = `socket_cpu_${socketType}`;
  group.userData.socketType = socketType;
  group.userData.role = 'socket_cpu';
  group.userData.heightM = pcbH + ihsH;
  group.userData.origin = 'bottom-contact';
  group.userData.growth = '+Y';

  const pcbMat = stdMat(socketType === 'AM5' ? '#123f38' : '#1a3f32', 0.05, 0.66);
  pcbMat.name = 'SFF_PCB_Matte';
  const pcb = new THREE.Mesh(new THREE.BoxGeometry(spec.widthMm * 0.001, pcbH, spec.depthMm * 0.001), pcbMat);
  pcb.name = 'cpu_pcb';
  pcb.position.y = pcbH / 2;
  pcb.castShadow = true;
  pcb.receiveShadow = true;
  group.add(pcb);

  const nickel = stdMat('#c5c8cc', 0.92, 0.28);
  nickel.name = 'SFF_Alu_Anodized_Nickel';
  const ihs = new THREE.Group();
  ihs.name = 'cpu_ihs';
  if (socketType === 'AM5') {
    const geo = new THREE.ExtrudeGeometry(am5IhsShape(), { depth: ihsH, bevelEnabled: false, steps: 1, curveSegments: 1 });
    geo.rotateX(-Math.PI / 2);
    geo.translate(0, pcbH, 0);
    const lid = new THREE.Mesh(geo, nickel);
    lid.name = 'cpu_ihs_lid';
    lid.castShadow = true;
    lid.receiveShadow = true;
    ihs.add(lid);
  } else {
    const lowerH = ihsH * 0.55;
    const upperH = ihsH - lowerH;
    const lower = new THREE.Mesh(
      new THREE.BoxGeometry(spec.widthMm * 0.001 - 0.0035, lowerH, spec.depthMm * 0.001 - 0.004),
      nickel,
    );
    lower.position.y = pcbH + lowerH / 2;
    const upper = new THREE.Mesh(
      new THREE.BoxGeometry(spec.widthMm * 0.001 - 0.009, upperH, spec.depthMm * 0.001 - 0.011),
      nickel,
    );
    upper.position.y = pcbH + lowerH + upperH / 2;
    lower.castShadow = true;
    upper.castShadow = true;
    lower.receiveShadow = true;
    upper.receiveShadow = true;
    ihs.add(lower, upper);
  }
  group.add(ihs);

  const smd = new THREE.Group();
  smd.name = 'cpu_smd';
  const smdMat = stdMat('#d9d3c7', 0.08, 0.48);
  const smdH = 0.00045;
  const edgeX = spec.widthMm * 0.001 * 0.5 - 0.001;
  const edgeZ = spec.depthMm * 0.001 * 0.5 - 0.001;
  const spots: Array<[number, number]> = [
    [-edgeX, -edgeZ * 0.55], [edgeX, -edgeZ * 0.55], [-edgeX, edgeZ * 0.55], [edgeX, edgeZ * 0.55],
    [-edgeX * 0.45, -edgeZ], [edgeX * 0.45, -edgeZ], [-edgeX * 0.45, edgeZ], [edgeX * 0.45, edgeZ],
  ];
  for (const [x, z] of spots) {
    const cap = new THREE.Mesh(new THREE.BoxGeometry(0.00115, smdH, 0.0008), smdMat);
    cap.position.set(x, pcbH + smdH / 2, z);
    smd.add(cap);
  }
  group.add(smd);

  const markGeo = new THREE.ConeGeometry(0.0011, 0.00055, 3);
  markGeo.rotateY(Math.PI / 6);
  const mark = new THREE.Mesh(markGeo, stdMat('#d4a24a', 0.4, 0.42));
  mark.name = 'cpu_align_mark';
  mark.position.set(spec.widthMm * 0.001 * 0.36, pcbH + 0.0003, -spec.depthMm * 0.001 * 0.36);
  group.add(mark);

  const label = socketType;
  const etchMat = stdMat('#6e747c', 0.35, 0.46);
  const map = etchTexture(label);
  if (map) {
    etchMat.map = map;
    etchMat.transparent = true;
    etchMat.opacity = 0.92;
  }
  const etch = new THREE.Mesh(new THREE.PlaneGeometry(0.012, 0.006), etchMat);
  etch.name = 'cpu_etch';
  etch.userData.label = label;
  etch.rotation.x = -Math.PI / 2;
  etch.position.y = pcbH + ihsH - 0.00005;
  group.add(etch);
  return group;
}

/**
 * Board-local seat: the package bottom is one CPU-height below the cooler datum along the cooler's local -Y,
 * and explode travel is halfway between the motherboard and the cooler.
 */
export function deriveSocketCpuFrame(
  cooler: Pick<SocketFrame, 'position' | 'quaternion' | 'extraTravel'>,
  heightM: number,
): { position: THREE.Vector3; quaternion: THREE.Quaternion; extraTravel: [number, number, number] } {
  const down = new THREE.Vector3(0, -heightM, 0).applyQuaternion(cooler.quaternion);
  return {
    position: cooler.position.clone().add(down),
    quaternion: cooler.quaternion.clone(),
    extraTravel: [
      cooler.extraTravel[0] * 0.5,
      cooler.extraTravel[1] * 0.5,
      cooler.extraTravel[2] * 0.5,
    ],
  };
}

export function findEmbeddedCpuDatum(board: THREE.Object3D): { position: THREE.Vector3; quaternion: THREE.Quaternion } | null {
  const found: THREE.Object3D[] = [];
  board.updateWorldMatrix(true, true);
  board.traverse((child) => {
    if (found.length || child === board) return;
    if (/^(socket_cpu|mate_am5|mate_cpu)$/i.test(child.name)) found.push(child);
  });
  const node = found[0];
  if (!node) return null;
  const inverse = board.matrixWorld.clone().invert();
  const local = new THREE.Matrix4().multiplyMatrices(inverse, node.matrixWorld);
  const position = new THREE.Vector3();
  const quaternion = new THREE.Quaternion();
  const scale = new THREE.Vector3();
  local.decompose(position, quaternion, scale);
  return { position, quaternion: quaternion.normalize() };
}

export function buildSocketCpuMount(
  board: THREE.Object3D,
  item: CpuSocketHost | null,
  cooler: Pick<SocketFrame, 'position' | 'quaternion' | 'extraTravel'>,
): {
  name: 'socket_cpu';
  mountInterface: 'cpu.package.v1';
  position: THREE.Vector3;
  quaternion: THREE.Quaternion;
  extraTravel: [number, number, number];
  mesh: THREE.Group;
  socketType: CpuSocketType;
  heightM: number;
} {
  const socketType = inferCpuSocketType(item);
  const heightM = socketCpuHeightM(socketType);
  const derived = deriveSocketCpuFrame(cooler, heightM);
  const embedded = findEmbeddedCpuDatum(board);
  const position = derived.position;
  if (embedded && embedded.position.distanceTo(cooler.position) >= 0.0015) {
    position.copy(embedded.position);
  }
  return {
    name: 'socket_cpu',
    mountInterface: 'cpu.package.v1',
    position,
    quaternion: derived.quaternion,
    extraTravel: derived.extraTravel,
    mesh: createSocketCpuMesh(socketType),
    socketType,
    heightM,
  };
}

/**
 * Builds Stage 1 Airflow visualization arrows (blue = cool intake, orange-red = warm exhaust).
 * Placed on Three.js layer 1 with toneMapped: false so colors remain crisp under AgX.
 *
 * FormD T1: the 'top' fan sockets are really the bottom dual-fan rail, so 'intake' flows UP (+Y) at
 * every `socket_fan_top_*` position, and subtle side-mesh arrows on -X/+X carry the opposite (exhaust/intake) flow.
 */
