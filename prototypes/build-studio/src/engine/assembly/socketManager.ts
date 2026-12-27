import * as THREE from 'three';
import { BOARD_SOCKET_DEFAULTS } from '../domain/datumDefaults';
import { isAioCooler } from './aioBuilder';
import { getCatalogItem } from '../domain/hardwareCatalog';
import { CATEGORY_SOCKET_PREFIX, MOUNT_INTERFACES, RAD_SOCKET_PREFIX, categoryOfSocket, composeChildFrame, extractSocketFrames, isGpuSocket, socketAcceptsInterface, socketFramesByPrefix, useBoardPcieSlot, type SocketFrame } from './matingSystem';
import { formatSocketLabel, type SocketOverlayManager, type SocketPinState } from './socketOverlay';
import { applyRailOffset } from './variableMounting';
import {
  computeEffectiveFanRail,
  computeSafeRangeForMountedFan,
  getFanSizeMm,
  isFanSocket,
  resolveAllFanSlotOffsets,
  resolveFanSlotOffsetMm,
} from './fanSlotLayout';
import type { MountMeta, SocketAnchor, TrackedNode } from '../core/engineInternals';
import type { CaseId, MountOptions, PartCategory, SocketId, SocketMarkerInfo } from '../domain/types';

/** Board-local explode offset of a child socket, in the parent anchor's axes. */
export function boardLocalExplodeDelta(
  parentQuaternion: THREE.Quaternion,
  extraTravel: readonly [number, number, number],
  explode: number,
): THREE.Vector3 {
  return new THREE.Vector3(extraTravel[0], extraTravel[1], extraTravel[2])
    .multiplyScalar(explode)
    .applyQuaternion(parentQuaternion);
}

// ---- Socket anchors ---------------------------------------------------------------------------------------

/** Live view of the engine state that owns socket anchors. */
export interface SocketAnchorHost {
  readonly sockets: Map<SocketId, SocketAnchor>;
  readonly socketRoot: THREE.Group;
  readonly caseNodes: readonly TrackedNode[];
  readonly mountOptions: MountOptions;
  readonly currentSpineDeltaX: number;
  caseSocketFrames: Map<SocketId, SocketFrame>;
  boardSocketFrames: Map<SocketId, SocketFrame>;
  layoutDirty: boolean;
  /** Mounted part per socket; with it, fan offsets are clamped against mounted rail neighbours. */
  readonly mountMeta?: ReadonlyMap<SocketId, MountMeta>;
  /** Sockets with a seated part (a socket counts as mounted only when listed here, if provided). */
  readonly mountedHardware?: ReadonlyMap<SocketId, unknown>;
  refreshSocketOverlay(): void;
}

/** Frames a board brings when no board GLB is mounted: the datum defaults every B850-I.glb also embeds. */
export function defaultBoardFrames(): Map<SocketId, SocketFrame> {
  const frames = new Map<SocketId, SocketFrame>();
  for (const def of BOARD_SOCKET_DEFAULTS) {
    frames.set(def.name, {
      name: def.name,
      mountInterface: def.mountInterface,
      compatibleInterfaces: [],
      exclusiveGroup: def.exclusiveGroup,
      spineFactor: 0,
      extraTravel: [...def.extraTravel],
      position: new THREE.Vector3(...def.position),
      quaternion: new THREE.Quaternion(...def.quaternion).normalize(),
    });
  }
  return frames;
}

/** Drops every anchor and rebuilds them from the case frames plus the default board frames. */
export function initSocketAnchors(host: SocketAnchorHost, caseFrames: ReadonlyMap<string, SocketFrame>): void {
  for (const sock of host.sockets.values()) {
    host.socketRoot.remove(sock.anchor);
  }
  host.sockets.clear();
  host.caseSocketFrames = new Map(caseFrames);
  host.boardSocketFrames = defaultBoardFrames();
  syncSocketAnchors(host);
}

/**
 * Adopts the `socket_cooler_*` / `socket_dimm_*` / `socket_gpu_*` Empties of the mounted board (or the datum
 * defaults when `board` is null). A socket of the same name in the case GLB (e.g. T1's riser) keeps priority.
 */
export function setBoardFrames(host: SocketAnchorHost, board: THREE.Object3D | null): void {
  const own = board ? extractSocketFrames(board) : new Map<string, SocketFrame>();
  const inherited = new Map<SocketId, SocketFrame>();
  for (const [name, frame] of own) {
    if (!name.startsWith(CATEGORY_SOCKET_PREFIX.mobo)) inherited.set(name, frame);
  }
  host.boardSocketFrames = inherited.size > 0 ? inherited : defaultBoardFrames();
  syncSocketAnchors(host);
  host.layoutDirty = true;
}

/** The case socket board-local frames are relative to: the one holding the board, else ITX, else the first. */
export function boardAnchorId(
  host: Pick<SocketAnchorHost, 'caseSocketFrames' | 'mountMeta' | 'mountedHardware'>,
): SocketId | undefined {
  const ids = socketFramesByPrefix(host.caseSocketFrames, CATEGORY_SOCKET_PREFIX.mobo).map((frame) => frame.name);
  const mounted = host.mountedHardware ?? host.mountMeta;
  return ids.find((id) => mounted?.has(id)) ?? ids.find((id) => id === 'socket_mobo_itx') ?? ids[0];
}

/** (Re)creates one anchor per case socket plus the board sockets the case does not override. */
export function syncSocketAnchors(host: SocketAnchorHost): void {
  const { sockets } = host;
  const wanted = new Map<SocketId, { frame: SocketFrame; parentSocket?: SocketId }>();
  for (const [name, frame] of host.caseSocketFrames) wanted.set(name, { frame });
  const boardAnchor = boardAnchorId(host);
  // A case with explicit direct GPU socket(s) (e.g. riser/sandwich or multi-slot chassis) owns GPU placement;
  // only inherit the board's PCIe slot when the case authors no direct pcie.x16.v1 socket (or opt-in board override).
  const caseOwnsDirectGpu = [...host.caseSocketFrames.values()].some(
    (f) => isGpuSocket(f.name) && socketAcceptsInterface(f, MOUNT_INTERFACES.gpu),
  );
  for (const [name, frame] of host.boardSocketFrames) {
    if (!boardAnchor) continue;
    const ownSlot = useBoardPcieSlot(host.caseSocketFrames, frame, boardAnchor);
    const blockedByCaseGpu = isGpuSocket(name) && caseOwnsDirectGpu && !ownSlot;
    if (!blockedByCaseGpu && (!wanted.has(name) || ownSlot)) {
      wanted.set(name, { frame, parentSocket: boardAnchor });
    }
  }
  for (const [id, sock] of [...sockets]) {
    if (wanted.has(id)) continue;
    sock.anchor.parent?.remove(sock.anchor);
    sockets.delete(id);
  }
  for (const [id, { frame, parentSocket }] of wanted) {
    let sock = sockets.get(id);
    if (!sock) {
      const anchor = new THREE.Group();
      anchor.name = id;
      host.socketRoot.add(anchor);
      sock = { id, anchor, frame, basePosition: frame.position.clone(), parentSocket };
      sockets.set(id, sock);
    }
    sock.anchor.userData.rearFanDepthMm = frame.rearFanDepthMm;
    sock.frame = frame;
    sock.parentSocket = parentSocket;
    sock.basePosition.copy(frame.position);
  }
  layoutSocketAnchors(host, 0);
}

/** Case-level socket frames (board sockets excluded), the input of fan rail inference. */
function caseSocketFrameMap(sockets: ReadonlyMap<SocketId, SocketAnchor> | undefined): Map<SocketId, SocketFrame> {
  const allFrames = new Map<SocketId, SocketFrame>();
  for (const [id, s] of sockets ?? []) if (!s.parentSocket) allFrames.set(id, s.frame);
  return allFrames;
}

/** Frame size (mm) of every fan currently mounted on a fan socket, keyed by socket id. */
export function buildMountedFanSizes(
  sockets: ReadonlyMap<SocketId, SocketAnchor> | undefined,
  mountMeta?: ReadonlyMap<SocketId, MountMeta>,
  mountedHardware?: ReadonlyMap<SocketId, unknown>,
): Map<SocketId, number> {
  const sizes = new Map<SocketId, number>();
  if (!mountMeta) return sizes;
  for (const id of sockets?.keys() ?? []) {
    if (!isFanSocket(id)) continue;
    if (mountedHardware && !mountedHardware.has(id)) continue;
    const meta = mountMeta.get(id);
    if (!meta?.partId) continue;
    sizes.set(id, getFanSizeMm(getCatalogItem(meta.partId)));
  }
  return sizes;
}

/**
 * Poses every socket anchor in `socketRoot` space: case sockets = authored pose + spine slide + explode travel;
 * board sockets = the mobo anchor's pose composed with their board-local frame (+ board-local explode travel).
 */
export function layoutSocketAnchors(host: SocketAnchorHost, explode: number): void {
  const { sockets, caseNodes } = host;
  const allFrames = caseSocketFrameMap(sockets);
  const mountedFanSizes = buildMountedFanSizes(sockets, host.mountMeta, host.mountedHardware);
  // Final rail offsets, neighbour-clamped: however an offset came in, mounted fans never overlap on a rail.
  const resolvedOffsets = resolveAllFanSlotOffsets({ frames: allFrames, mountedFanSizes, options: host.mountOptions });
  for (const sock of sockets.values()) {
    if (sock.parentSocket) continue;
    const { frame, anchor } = sock;
    anchor.position.copy(sock.basePosition);
    if (isFanSocket(sock.id)) {
      const rail = computeEffectiveFanRail(sock.id, allFrames);
      if (rail) {
        const offsetMm = resolvedOffsets.get(sock.id) ?? resolveFanSlotOffsetMm(sock.id, rail, host.mountOptions);
        anchor.position.addScaledVector(rail.axis, offsetMm / 1000);
      }
    } else {
      applyRailOffset(anchor.position, frame, host.mountOptions.fanRailOffsetMm);
    }
    anchor.quaternion.copy(frame.quaternion);
    if (frame.spineFactor) anchor.position.x += host.currentSpineDeltaX * frame.spineFactor;
    if (explode > 0) {
      const followed = frame.followPartPrefix
        ? caseNodes.find((n) => n.object.name.startsWith(frame.followPartPrefix!) || n.label.startsWith(frame.followPartPrefix!))
        : undefined;
      if (followed) anchor.position.addScaledVector(followed.travelMeters, explode);
      anchor.position.add(new THREE.Vector3(...frame.extraTravel).multiplyScalar(explode));
    }
  }
  for (const sock of sockets.values()) {
    if (!sock.parentSocket) continue;
    const parent = sockets.get(sock.parentSocket);
    if (!parent) continue;
    const pose = composeChildFrame(parent.anchor.position, parent.anchor.quaternion, sock.frame);
    sock.anchor.position.copy(pose.position);
    sock.anchor.quaternion.copy(pose.quaternion);
    if (explode > 0) {
      sock.anchor.position.add(boardLocalExplodeDelta(parent.anchor.quaternion, sock.frame.extraTravel, explode));
    }
  }
  host.refreshSocketOverlay();
}

// ---- Interactive 3D socket pins ---------------------------------------------------------------------------

export interface PinnableSocket {
  id: SocketId;
  sock: SocketAnchor;
  category: PartCategory;
}

/** Live view of the engine state the socket pin overlay reads. Fields may be absent on partially built engines. */
export interface SocketPinHost {
  readonly overlay: SocketOverlayManager | undefined;
  /** Pins are shown and pickable (markers on, not capturing, not in multi-case compare). */
  readonly interactive: boolean;
  readonly sockets: ReadonlyMap<SocketId, SocketAnchor> | undefined;
  readonly mountedSocketIds: ReadonlySet<SocketId> | ReadonlyMap<SocketId, unknown> | undefined;
  readonly mountMeta: ReadonlyMap<SocketId, MountMeta>;
  /** Mount options for fan rail offsets; without them `railOffsetMm` / `railSafeRange` are left unset. */
  readonly mountOptions?: MountOptions;
  readonly coolerId: string | null;
  readonly caseId: CaseId;
  readonly caseRoot: THREE.Object3D;
  readonly camera: THREE.Camera & { quaternion: THREE.Quaternion };
  readonly container: HTMLElement;
  readonly hoveredSocketId: SocketId | null;
  readonly selectedSocketId: SocketId | null;
  readonly onSocketAnchorMove:
    | ((positions: { selected?: { x: number; y: number } | null; hovered?: { x: number; y: number } | null }) => void)
    | undefined;
}

/** Sockets that get a pin: user-mountable ones (board sockets only once a board is mounted). */
export function pinnableSockets(host: SocketPinHost): PinnableSocket[] {
  const hasBoard = [...(host.mountedSocketIds?.keys() ?? [])].some((id) => id.startsWith('socket_mobo_'));
  const aioActive = isAioCooler(getCatalogItem(host.coolerId));
  const hasRadSocket = [...(host.sockets?.keys() ?? [])].some((id) => id.startsWith(RAD_SOCKET_PREFIX));
  const mounted = host.mountedSocketIds;
  const radOnTop = aioActive && hasRadSocket
    && ![...(mounted?.keys() ?? [])].some((id) => id.startsWith(RAD_SOCKET_PREFIX) && !id.startsWith('socket_rad_top'));
  const covered = new Set([...(host.sockets ?? [])].flatMap(([id, { frame }]) => (mounted?.has(id) ? frame.coversFanSlots ?? [] : [])));
  const out: PinnableSocket[] = [];
  for (const [id, sock] of host.sockets ?? []) {
    if (id === 'socket_cpu') continue;
    const category = categoryOfSocket(id);
    if (!category || (sock.parentSocket && !hasBoard)) continue;
    // Standalone top fan sockets are superseded by the radiator while an AIO is mounted.
    // Front / bottom / side fan sockets stay pinnable alongside the radiator.
    if (covered.has(id) || (radOnTop && id.startsWith('socket_fan_top_'))) continue;
    out.push({ id, sock, category });
  }
  return out;
}

export function socketWorldPosition(sock: SocketAnchor, target = new THREE.Vector3()): THREE.Vector3 {
  sock.anchor.updateWorldMatrix(true, false);
  return sock.anchor.getWorldPosition(target);
}

export function projectSocketToScreen(host: SocketPinHost, socketId: SocketId): { x: number; y: number } | null {
  const sock = host.sockets?.get(socketId);
  if (!sock) return null;
  const ndc = socketWorldPosition(sock).project(host.camera);
  if (ndc.z > 1 || ndc.z < -1) return null;
  const width = host.container.clientWidth;
  const height = host.container.clientHeight;
  return { x: (ndc.x * 0.5 + 0.5) * width, y: (-ndc.y * 0.5 + 0.5) * height };
}

/** Pushes pin visibility, world positions and colour states into the overlay. */
export function refreshSocketOverlay(host: SocketPinHost): void {
  const overlay = host.overlay;
  if (!overlay) return;
  const visible = host.interactive;
  overlay.root.visible = visible;
  if (!visible) return;
  host.caseRoot.updateWorldMatrix(true, false);
  const entries: SocketPinState[] = pinnableSockets(host).map(({ id, sock }) => ({
    socketId: id,
    position: socketWorldPosition(sock),
    occupied: Boolean(host.mountedSocketIds?.has(id)),
    hovered: id === host.hoveredSocketId,
    selected: id === host.selectedSocketId,
  }));
  overlay.sync(entries);
  overlay.updateBillboards(host.camera.quaternion);
  emitSocketAnchorMove(host);
}

/** Reports screen-space anchors of the selected / hovered pins (camera orbit, layout shifts). */
export function emitSocketAnchorMove(host: SocketPinHost): void {
  const { selectedSocketId: selected, hoveredSocketId: hovered } = host;
  if (!host.interactive || (!selected && !hovered)) return;
  const cb = host.onSocketAnchorMove;
  if (!cb) return;
  cb({
    ...(selected ? { selected: projectSocketToScreen(host, selected) } : {}),
    ...(hovered ? { hovered: projectSocketToScreen(host, hovered) } : {}),
  });
}

export function getSocketInfos(host: SocketPinHost): SocketMarkerInfo[] {
  const infos: SocketMarkerInfo[] = [];
  const allFrames = caseSocketFrameMap(host.sockets);
  const options = host.mountOptions;
  const mountedFanSizes = options
    ? buildMountedFanSizes(
        host.sockets,
        host.mountMeta,
        host.mountedSocketIds instanceof Map ? host.mountedSocketIds : undefined,
      )
    : new Map<SocketId, number>();
  if (options && host.mountedSocketIds && !(host.mountedSocketIds instanceof Map)) {
    for (const id of [...mountedFanSizes.keys()]) if (!host.mountedSocketIds.has(id)) mountedFanSizes.delete(id);
  }
  const resolvedOffsets = options
    ? resolveAllFanSlotOffsets({ frames: allFrames, mountedFanSizes, options })
    : new Map<SocketId, number>();
  for (const { id, sock, category } of pinnableSockets(host)) {
    const meta = host.mountMeta.get(id);
    const fanRail = isFanSocket(id) ? computeEffectiveFanRail(id, allFrames) : null;
    const rail = isFanSocket(id) ? fanRail : sock.frame.rail ?? null;
    const railSafeRange = fanRail && options
      ? computeSafeRangeForMountedFan({ socketId: id, frames: allFrames, mountedFanSizes, options, resolvedOffsets }) ?? undefined
      : undefined;
    const railOffsetMm = fanRail && options
      ? resolvedOffsets.get(id) ?? resolveFanSlotOffsetMm(id, fanRail, options)
      : undefined;
    infos.push({
      socketId: id,
      category,
      label: formatSocketLabel(id, host.caseId, sock.frame.label),
      mountInterface: sock.frame.mountInterface,
      compatibleInterfaces: sock.frame.compatibleInterfaces,
      occupied: Boolean(host.mountedSocketIds?.has(id)),
      mountedPartId: meta?.partId ?? null,
      mountedPartName: meta?.partName ?? null,
      isRadiatorSocket: id.startsWith(RAD_SOCKET_PREFIX),
      hasRail: Boolean(rail),
      railRange: rail ? [rail.min, rail.max] : undefined,
      railSafeRange,
      railOffsetMm,
      screenPos: projectSocketToScreen(host, id) ?? { x: 0, y: 0 },
    });
  }
  return infos;
}

/** Converts a pointer event to NDC on `canvas` and sets up `raycaster` from `camera`. False for a zero-size canvas. */
export function setRaycasterFromPointer(
  raycaster: THREE.Raycaster,
  canvas: HTMLCanvasElement,
  camera: THREE.Camera,
  event: Pick<MouseEvent, 'clientX' | 'clientY'>,
): boolean {
  const rect = canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return false;
  raycaster.setFromCamera(
    new THREE.Vector2(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1,
    ),
    camera,
  );
  return true;
}

export function pickSocket(
  overlay: SocketOverlayManager,
  raycaster: THREE.Raycaster,
  canvas: HTMLCanvasElement,
  camera: THREE.Camera,
  event: Pick<MouseEvent, 'clientX' | 'clientY'>,
): SocketId | null {
  if (!setRaycasterFromPointer(raycaster, canvas, camera, event)) return null;
  return overlay.pick(raycaster);
}
