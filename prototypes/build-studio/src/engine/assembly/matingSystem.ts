import * as THREE from 'three';
import assetCompatRules from '../../../backend/data/asset_compat_rules.json';
import { canonicalMountInterface } from '../domain/glb/rules';
import { fitRadiatorFan } from './radiatorFan';
import { deriveRadiatorFrames, radiatorInterface } from './radiatorSlots';
import type { PartCategory } from '../domain/types';

/**
 * Mechanical Datum Contract v2 — single rigid-body mating.
 *
 *  - Every part GLB carries a `mate_primary` Empty at its local origin (identity rotation, unit scale).
 *  - Every parent GLB (case, motherboard) carries 6-DoF `socket_*` Empties (translation + rotation + extras).
 *  - Mounting is therefore one operation: parent the part to the socket anchor and zero its local transform.
 *    No dimensions, categories or product names take part in the maths (see {@link mountToSocket}).
 */

export const SPEC_VERSION = '2.0';
export const MATE_NODE = 'mate_primary';

/** Names shared with the server validator and the asset scripts. */
export const MOUNT_INTERFACES = assetCompatRules.mountInterfaces;
export { canonicalMountInterface };

const PSU_INTERFACE_BY_FORM_FACTOR: Record<string, string> = {
  TFX: 'psu.tfx.v1',
  SFX: MOUNT_INTERFACES.psuSfx,
  'SFX-L': MOUNT_INTERFACES.psuSfx,
  ATX: MOUNT_INTERFACES.psuAtx,
  'Flex ATX': MOUNT_INTERFACES.psuFlex,
};

const INTERFACE_BY_CATEGORY: Record<Exclude<PartCategory, 'psu'>, string> = {
  mobo: MOUNT_INTERFACES.mobo,
  ram: MOUNT_INTERFACES.ram,
  gpu: MOUNT_INTERFACES.gpu,
  cooler: MOUNT_INTERFACES.cooler,
  fan_top: MOUNT_INTERFACES.fan,
  fan_rear: MOUNT_INTERFACES.fan,
};

/** Fan interface inferred from the fan's frame size (mm). */
function fanInterfaceForSize(fanSizeMm: number): string {
  if (fanSizeMm >= 170) return 'fan.180.v1';
  if (fanSizeMm >= 135) return 'fan.140.v1';
  if (fanSizeMm <= 85) return 'fan.80.v1';
  if (fanSizeMm <= 96) return 'fan.92.v1';
  return MOUNT_INTERFACES.fan;
}

/**
 * Default `mountInterface` of a part that does not state one (PSUs depend on their form factor, fans on their
 * frame size when `fanSizeMm` is given).
 */
export function deriveMountInterface(category: PartCategory, formFactor?: string, fanSizeMm?: number): string {
  if ((category === 'fan_top' || category === 'fan_rear') && typeof fanSizeMm === 'number' && Number.isFinite(fanSizeMm)) {
    return fanInterfaceForSize(fanSizeMm);
  }
  if (category === 'mobo' && formFactor === 'Micro-ATX') return 'mobo.matx.v1';
  if (category === 'mobo' && formFactor === 'ATX') return 'mobo.atx.v1';
  if (category === 'psu') return PSU_INTERFACE_BY_FORM_FACTOR[formFactor ?? 'SFX'] ?? MOUNT_INTERFACES.psuSfx;
  return INTERFACE_BY_CATEGORY[category];
}

/** Naming vocabulary: which `socket_*` family hosts each part category. */
export const CATEGORY_SOCKET_PREFIX: Record<PartCategory, string> = {
  mobo: 'socket_mobo_',
  ram: 'socket_dimm_',
  gpu: 'socket_gpu_',
  psu: 'socket_psu_',
  cooler: 'socket_cooler_',
  fan_top: 'socket_fan_top_',
  fan_rear: 'socket_fan_rear_',
};
export const RAD_SOCKET_PREFIX = 'socket_rad_';

const BOARD_INTERFACE_BY_TOKEN: Record<string, string> = { matx: 'mobo.matx.v1', atx: 'mobo.atx.v1', eatx: 'mobo.atx.v1' };

/**
 * Interface of a board socket that states none: the size in its name, else the shared datum that takes Mini-ITX
 * boards. The server chooses boards by the same rule (`_mobo_socket_interfaces` in `case_derivation.py`).
 */
function boardInterfaceByName(socketName: string): string {
  const token = /^socket_mobo_([a-z]+)/.exec(socketName)?.[1] ?? '';
  return BOARD_INTERFACE_BY_TOKEN[token] ?? MOUNT_INTERFACES.mobo;
}

/** Inverse of {@link CATEGORY_SOCKET_PREFIX} (radiator sockets belong to the cooler). */
export function categoryOfSocket(socketName: string): PartCategory | null {
  if (socketName.startsWith(RAD_SOCKET_PREFIX)) return 'cooler';
  for (const [category, prefix] of Object.entries(CATEGORY_SOCKET_PREFIX)) {
    if (socketName.startsWith(prefix)) return category as PartCategory;
  }
  // Front / bottom / side fan zones reuse the catalogue's standalone fan category.
  if (socketName.startsWith('socket_fan_')) return 'fan_top';
  return null;
}

export interface SocketFrame {
  preferBoardSlot?: boolean;
  name: string;
  /** Optional human-readable label authored in GLB `extras.label` (e.g. "후면 라이저", "수직 장착"). */
  label?: string;
  mountInterface: string;
  /** Extra interfaces accepted on top of `mountInterface` (e.g. Flex ATX on an SFX bracket) */
  compatibleInterfaces: readonly string[];
  /** Supported fan diameters (mm) authored in `extras.sizes_mm` when present. */
  fanSizesMm?: readonly number[];
  /** Authored default airflow direction in `extras.default_dir` when present. */
  fanDefaultDir?: 'intake' | 'exhaust';
  rearFanDepthMm?: number;
  rail?: { axis: THREE.Vector3; min: number; max: number };
  exclusiveGroup?: string;
  /** Fan sockets a radiator on this socket takes up (radiator sockets derived from fan slots only). */
  coversFanSlots?: readonly string[];
  /** Case part label prefix whose explode travel this socket follows */
  followPartPrefix?: string;
  /** 1 = rides with the sliding spine */
  spineFactor: number;
  /** Explode travel in the parent's axes (meters) */
  extraTravel: [number, number, number];
  /** Pose relative to the extraction root */
  position: THREE.Vector3;
  quaternion: THREE.Quaternion;
}

const asVec3 = (value: unknown): [number, number, number] =>
  Array.isArray(value) && value.length === 3 && value.every((n) => typeof n === 'number' && Number.isFinite(n))
    ? [value[0], value[1], value[2]]
    : [0, 0, 0];

/**
 * Reads every `socket_*` Empty below `root` as a 6-DoF frame relative to `root`'s own space
 * (the node's glTF `extras` arrive as `userData`). Fan slots that take a radiator also yield a `socket_rad_*` frame.
 */
export function extractSocketFrames(root: THREE.Object3D): Map<string, SocketFrame> {
  root.updateWorldMatrix(true, true);
  const inverse = root.matrixWorld.clone().invert();
  const frames = new Map<string, SocketFrame>();
  const matrix = new THREE.Matrix4();
  const scale = new THREE.Vector3();
  root.traverse((node) => {
    if (!node.name.startsWith('socket_') || frames.has(node.name)) return;
    const extras = node.userData ?? {};
    const position = new THREE.Vector3();
    const quaternion = new THREE.Quaternion();
    matrix.multiplyMatrices(inverse, node.matrixWorld).decompose(position, quaternion, scale);
    const compatible = Array.isArray(extras.compatibleInterfaces)
      ? extras.compatibleInterfaces.filter((v: unknown): v is string => typeof v === 'string')
      // Shape-based designs cannot carry lists of strings.
      : typeof extras.compatibleInterfaces === 'string' ? extras.compatibleInterfaces.split(/[,\s]+/).filter(Boolean) : [];
    const fanSizesMm = Array.isArray(extras.sizes_mm)
      ? extras.sizes_mm
        .filter((v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0)
        .map((mm) => (mm === 91 ? 92 : mm))
      : undefined;
    if (node.name.startsWith('socket_fan_') && fanSizesMm?.length) {
      const merged = new Set(compatible);
      for (const mm of fanSizesMm) merged.add(fanInterfaceForSize(mm));
      compatible.splice(0, compatible.length, ...merged);
    }
    if (/^socket_(fan|rad)_/.test(node.name) && typeof extras.rad_support_mm === 'number') {
      const id = radiatorInterface(extras.rad_support_mm);
      if (extras.mountInterface !== id && !compatible.includes(id)) compatible.push(id);
    }
    const declared = typeof extras.mountInterface === 'string' ? extras.mountInterface : '';
    const undeclaredBoard = node.name.startsWith(CATEGORY_SOCKET_PREFIX.mobo) && !declared && !compatible.some(Boolean);
    const label = typeof extras.label === 'string' && extras.label.trim() ? extras.label.trim() : undefined;
    const fanDefaultDir = extras.default_dir === 'intake' || extras.default_dir === 'exhaust'
      ? extras.default_dir
      : undefined;
    frames.set(node.name, {
      name: node.name,
      label,
      mountInterface: undeclaredBoard ? boardInterfaceByName(node.name) : declared,
      compatibleInterfaces: compatible,
      fanSizesMm: fanSizesMm?.length ? fanSizesMm : undefined,
      fanDefaultDir,
      preferBoardSlot: extras.preferBoardSlot === true,
      rearFanDepthMm: extras.rearFanDepthMm,
      rail: Array.isArray(extras.rail_axis) && Number.isFinite(extras.rail_min_mm) && Number.isFinite(extras.rail_max_mm)
        ? { axis: new THREE.Vector3(...asVec3(extras.rail_axis)).normalize(), min: extras.rail_min_mm, max: extras.rail_max_mm }
        : undefined,
      exclusiveGroup: typeof extras.exclusiveGroup === 'string' ? extras.exclusiveGroup : undefined,
      followPartPrefix: typeof extras.followPartPrefix === 'string' ? extras.followPartPrefix : undefined,
      spineFactor: typeof extras.spineFactor === 'number' ? extras.spineFactor : 0,
      extraTravel: asVec3(extras.extraTravel),
      position,
      quaternion: quaternion.normalize(),
    });
  });
  for (const frame of deriveRadiatorFrames(frames)) frames.set(frame.name, frame);
  return frames;
}

export function socketAcceptsInterface(frame: SocketFrame, mountInterface: string): boolean {
  const target = canonicalMountInterface(mountInterface);
  return [frame.mountInterface, ...frame.compatibleInterfaces].some(
    id => canonicalMountInterface(id) === target
  );
}

export function isGpuSocket(socketName: string): boolean {
  return socketName.startsWith(CATEGORY_SOCKET_PREFIX.gpu);
}

/** All GPU mount sockets in deterministic order (`socket_gpu_pcie` first, then natural order). */
export function gpuSocketFrames(frames: ReadonlyMap<string, SocketFrame>): SocketFrame[] {
  return [...frames.values()]
    .filter((f) => isGpuSocket(f.name) && (
      socketAcceptsInterface(f, MOUNT_INTERFACES.gpu) || socketAcceptsInterface(f, 'gpu.vertical.v1')
    ))
    .sort((a, b) => {
      if (a.name === 'socket_gpu_pcie' && b.name !== 'socket_gpu_pcie') return -1;
      if (b.name === 'socket_gpu_pcie' && a.name !== 'socket_gpu_pcie') return 1;
      return naturalOrder(a.name, b.name);
    });
}

const naturalOrder = (a: string, b: string) => a.localeCompare(b, 'en', { numeric: true });

/** Frames whose name starts with `prefix`, in natural order (`socket_fan_top_1`, `socket_fan_top_2`, ...; `socket_gpu_pcie` first). */
export function socketFramesByPrefix(frames: ReadonlyMap<string, SocketFrame>, prefix: string): SocketFrame[] {
  return [...frames.values()]
    .filter((f) => f.name.startsWith(prefix))
    .sort((a, b) => {
      if (prefix === CATEGORY_SOCKET_PREFIX.gpu) {
        if (a.name === 'socket_gpu_pcie' && b.name !== 'socket_gpu_pcie') return -1;
        if (b.name === 'socket_gpu_pcie' && a.name !== 'socket_gpu_pcie') return 1;
      }
      return naturalOrder(a.name, b.name);
    });
}

/**
 * Sockets of one family that physically accept `mountInterface`. A mismatching interface yields an empty list,
 * so an ATX PSU is never force-mounted on an SFX bracket.
 */
export function matchSockets(
  frames: ReadonlyMap<string, SocketFrame>,
  prefix: string,
  mountInterface: string,
): SocketFrame[] {
  const claimed = new Set<string>();
  return socketFramesByPrefix(frames, prefix).filter(f => {
    if (!socketAcceptsInterface(f, mountInterface)) return false;
    if (!f.exclusiveGroup) return true;
    if (claimed.has(f.exclusiveGroup)) return false;
    claimed.add(f.exclusiveGroup);
    return true;
  });
}

/**
 * The only mounting operation: the part's `mate_primary` (== its local origin) coincides with the socket frame.
 * Call sites must not add dimension maths, category branches or product-name branches around it.
 */
export function mountToSocket(socketAnchor: THREE.Object3D, partGroup: THREE.Object3D): void {
  fitRadiatorFan(partGroup, socketAnchor.userData.rearFanDepthMm);
  socketAnchor.add(partGroup);
  partGroup.position.set(0, 0, 0);
  partGroup.quaternion.identity();
  partGroup.scale.setScalar(1);
}

/** Composes a child socket (authored in its parent GLB's local space) with the parent's world-space pose. */
export function composeChildFrame(
  parentPosition: THREE.Vector3,
  parentQuaternion: THREE.Quaternion,
  child: Pick<SocketFrame, 'position' | 'quaternion'>,
): { position: THREE.Vector3; quaternion: THREE.Quaternion } {
  return {
    position: child.position.clone().applyQuaternion(parentQuaternion).add(parentPosition),
    quaternion: parentQuaternion.clone().multiply(child.quaternion),
  };
}


/** An opt-in board can replace the standard 159 mm ATX placeholder, never a displaced riser. */
export function useBoardPcieSlot(
  frames: ReadonlyMap<string, SocketFrame>,
  frame: SocketFrame,
  boardSocket = 'socket_mobo_itx',
): boolean {
  if (frame.name !== 'socket_gpu_pcie' || !frame.preferBoardSlot) return false;
  const board = frames.get(boardSocket);
  const gpu = frames.get(frame.name);
  if (!gpu || !board || !socketAcceptsInterface(board, 'mobo.atx.v1')) return false;
  const local = gpu.position.clone().sub(board.position).applyQuaternion(board.quaternion.clone().invert());
  const direct = board.quaternion.clone().multiply(frame.quaternion);
  return direct.angleTo(gpu.quaternion) < .001 &&
    local.distanceTo(new THREE.Vector3(.0885, .00864, .159)) < .0001;
}
