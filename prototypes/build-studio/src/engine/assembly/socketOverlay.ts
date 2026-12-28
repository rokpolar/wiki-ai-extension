import * as THREE from 'three';
import { adapters } from '../../../backend/data/sffwiki_seed.json';
import { isAioCooler } from './aioBuilder';
import { getCaseProfile } from '../domain/caseProfiles';
import { getSeedCase } from '../domain/caseRegistry';
import { isFanSocket } from './fanSlotLayout';
import { canonicalMountInterface, categoryOfSocket, deriveMountInterface, MOUNT_INTERFACES } from './matingSystem';
import type { CaseId, HardwareCatalogItem, PartCategory, SocketId, SocketMarkerInfo } from '../domain/types';

/** Interface a part must expose to plug into the child socket of an official adapter plate. */
const ADAPTER_CHILD_INTERFACE: Record<string, string> = {
  socket_psu_sfx: MOUNT_INTERFACES.psuSfx,
  socket_gpu_pcie: MOUNT_INTERFACES.gpu,
};

function isSandwichCase(caseId: CaseId): boolean {
  try {
    return getSeedCase(caseId).layout === 'sandwich';
  } catch {
    return false;
  }
}

const numberSuffix = (socketId: string): string => /_(\d+)$/.exec(socketId)?.[1] ?? '';

/** Friendly Korean label of a `socket_*` Empty. Prefers authored `extras.label` when provided. */
export function formatSocketLabel(socketId: SocketId, caseId: CaseId, authoredLabel?: string): string {
  const custom = authoredLabel?.trim();
  if (custom) return custom;
  const n = numberSuffix(socketId);
  const numbered = (base: string) => (n ? `${base} #${n}` : base);
  if (socketId.startsWith('socket_mobo_')) return '메인보드';
  if (socketId === 'socket_cpu') return 'CPU';
  if (socketId.startsWith('socket_rad_')) return 'AIO 라디에이터';
  switch (socketId) {
    case 'socket_gpu_pcie': return isSandwichCase(caseId) ? '그래픽카드 (라이저)' : '그래픽카드 (PCIe)';
    case 'socket_gpu_vertical': return '그래픽카드 (수직 라이저)';
    case 'socket_gpu_riser': return '그래픽카드 (라이저)';
    case 'socket_psu_sfx': return getCaseProfile(caseId).getPsuSocketLabel();
    case 'socket_psu_sfx_side': return '파워 (측면 SFX)';
    case 'socket_psu_atx': return '파워 (ATX 브래킷)';
    case 'socket_psu_flex': return '파워 (Flex ATX)';
    case 'socket_cooler_cpu': return 'CPU 쿨러';
    default: break;
  }
  if (socketId.startsWith('socket_gpu_')) {
    const suffix = socketId.slice('socket_gpu_'.length);
    if (/^\d+$/.test(suffix)) return `그래픽카드 위치 #${suffix}`;
    return `그래픽카드 (${suffix.replace(/_/g, ' ')})`;
  }
  if (socketId.startsWith('socket_dimm_')) return numbered('RAM 슬롯');
  if (socketId.startsWith('socket_fan_top_')) return numbered(getCaseProfile(caseId).getTopFanLabel());
  if (socketId.startsWith('socket_fan_rear_')) return numbered('후면 팬');
  if (socketId.startsWith('socket_fan_front_')) return numbered('전면 팬');
  if (socketId.startsWith('socket_fan_bottom_')) return numbered('하단 팬');
  if (socketId.startsWith('socket_fan_side_')) return numbered('측면 팬');
  const fallback: Record<PartCategory, string> = {
    mobo: '메인보드', ram: 'RAM 슬롯', gpu: '그래픽카드', psu: '파워', cooler: 'CPU 쿨러', fan_top: '상단 팬', fan_rear: '후면 팬',
  };
  const category = categoryOfSocket(socketId);
  return category ? numbered(fallback[category]) : socketId.replace(/^socket_/, '');
}

type SocketCompatInput = Pick<SocketMarkerInfo,
  'socketId' | 'category' | 'mountInterface' | 'compatibleInterfaces' | 'isRadiatorSocket'>;

/** True when `item` can be mounted on `socket`, directly or through an official adapter plate. */
export function isPartCompatibleWithSocket(item: HardwareCatalogItem, socket: SocketCompatInput): boolean {
  const categoryMatches = isFanSocket(socket.socketId)
    ? item.category === 'fan_top' || item.category === 'fan_rear'
    : item.category === socket.category;
  if (!categoryMatches) return false;
  if (socket.isRadiatorSocket) return isAioCooler(item);
  const itemInterface = canonicalMountInterface(
    item.mountInterface ?? deriveMountInterface(
      item.category, item.formFactor ?? item.specs.formFactor, item.specs.fanSizeMm ?? item.specs.widthMm),
  );
  const accepted = [socket.mountInterface, ...socket.compatibleInterfaces].map(canonicalMountInterface);
  if (accepted.includes(itemInterface)) return true;
  return adapters.some((adapter) => {
    if (!accepted.includes(canonicalMountInterface(adapter.mountInterface))) return false;
    const childInterface = ADAPTER_CHILD_INTERFACE[adapter.childSocket]
      ?? (categoryOfSocket(adapter.childSocket) ? deriveMountInterface(categoryOfSocket(adapter.childSocket)!) : null);
    return childInterface ? canonicalMountInterface(childInterface) === itemInterface : false;
  });
}

export interface SocketPinState {
  socketId: SocketId;
  /** World-space position of the socket frame (meters). */
  position: THREE.Vector3;
  occupied: boolean;
  hovered?: boolean;
  selected?: boolean;
}

export const SOCKET_PIN_COLORS = {
  empty: '#38bdf8',
  occupied: '#34d399',
  active: '#f24405',
} as const;

const ACTIVE_SCALE = 1.32;

interface Marker {
  group: THREE.Group;
  ring: THREE.Mesh<THREE.RingGeometry, THREE.MeshBasicMaterial>;
  core: THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>;
  hit: THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>;
}

/** Interactive 3D pins on every user-mountable socket. */
export class SocketOverlayManager {
  public readonly root = new THREE.Group();
  private readonly markers = new Map<SocketId, Marker>();
  private readonly ringGeometry = new THREE.RingGeometry(0.0085, 0.0115, 24);
  private readonly coreGeometry = new THREE.SphereGeometry(0.0055, 16, 12);
  private readonly hitGeometry = new THREE.SphereGeometry(0.018, 12, 10);
  private disposed = false;

  constructor() {
    this.root.name = 'socket_markers_overlay';
  }

  public get markerCount(): number {
    return this.markers.size;
  }

  public hasMarker(socketId: SocketId): boolean {
    return this.markers.has(socketId);
  }

  public getMarker(socketId: SocketId): THREE.Group | undefined {
    return this.markers.get(socketId)?.group;
  }

  public static colorFor(state: Pick<SocketPinState, 'occupied' | 'hovered' | 'selected'>): string {
    if (state.hovered || state.selected) return SOCKET_PIN_COLORS.active;
    return state.occupied ? SOCKET_PIN_COLORS.occupied : SOCKET_PIN_COLORS.empty;
  }

  public sync(entries: readonly SocketPinState[]): void {
    if (this.disposed) return;
    const wanted = new Set<SocketId>();
    for (const entry of entries) {
      if (entry.socketId === 'socket_cpu') continue;
      wanted.add(entry.socketId);
      const marker = this.markers.get(entry.socketId) ?? this.createMarker(entry.socketId);
      marker.group.position.copy(entry.position);
      const active = Boolean(entry.hovered || entry.selected);
      marker.group.scale.setScalar(active ? ACTIVE_SCALE : 1);
      const color = SocketOverlayManager.colorFor(entry);
      marker.ring.material.color.set(color);
      marker.core.material.color.set(color);
    }
    for (const [id, marker] of [...this.markers]) {
      if (wanted.has(id)) continue;
      this.disposeMarker(marker);
      this.markers.delete(id);
    }
  }

  /** Rings always face the viewer. */
  public updateBillboards(cameraQuaternion: THREE.Quaternion): void {
    for (const { ring } of this.markers.values()) ring.quaternion.copy(cameraQuaternion);
  }

  public pick(raycaster: THREE.Raycaster): SocketId | null {
    if (this.disposed || !this.root.visible || this.markers.size === 0) return null;
    this.root.updateWorldMatrix(true, true);
    const hits = raycaster.intersectObjects([...this.markers.values()].map((m) => m.hit), false);
    const id = hits[0]?.object.userData.socketId;
    return typeof id === 'string' ? id : null;
  }

  public dispose(): void {
    if (this.disposed) return;
    for (const marker of this.markers.values()) this.disposeMarker(marker);
    this.markers.clear();
    this.ringGeometry.dispose();
    this.coreGeometry.dispose();
    this.hitGeometry.dispose();
    this.root.removeFromParent();
    this.disposed = true;
  }

  private createMarker(socketId: SocketId): Marker {
    const make = (opts: THREE.MeshBasicMaterialParameters) =>
      new THREE.MeshBasicMaterial({ toneMapped: false, depthTest: false, transparent: true, side: THREE.DoubleSide, ...opts });
    const ring = new THREE.Mesh(this.ringGeometry, make({ color: SOCKET_PIN_COLORS.empty }));
    ring.renderOrder = 8;
    const core = new THREE.Mesh(this.coreGeometry, make({ color: SOCKET_PIN_COLORS.empty }));
    core.renderOrder = 9;
    const hit = new THREE.Mesh(this.hitGeometry, make({ opacity: 0, depthWrite: false }));
    hit.userData.socketId = socketId;
    const group = new THREE.Group();
    group.name = `socket_marker_${socketId}`;
    group.add(ring, core, hit);
    this.root.add(group);
    const marker = { group, ring, core, hit };
    this.markers.set(socketId, marker);
    return marker;
  }

  private disposeMarker(marker: Marker): void {
    marker.group.removeFromParent();
    marker.ring.material.dispose();
    marker.core.material.dispose();
    marker.hit.material.dispose();
  }
}
