import * as THREE from 'three';
import type { PartCategory, SocketId, VolumetricInterferenceItem } from './types';

export interface MountedVolumeEntry {
  socketId: SocketId;
  category: PartCategory | 'aio_radiator';
  label: string;
  root: THREE.Object3D;
}

type Cat = PartCategory | 'aio_radiator';

const DEFAULT_THRESHOLD_MM = 2;
const MOBO_THRESHOLD_MM = 3;
/**
 * Tower coolers (PA120) overhang the first DIMM: the shipped DIMM heat-spreader fins and the cooler's nominal
 * fin-stack envelope interpenetrate by up to ~3.4 mm in every seed case's own default build (CAD tolerance, not
 * a real clash). Anything deeper than this is still reported.
 */
const RAM_COOLER_THRESHOLD_MM = 4;
const MIN_VOLUME_MM3 = 400;
const CASE_TOLERANCE_M = 0.0025;
const CRITICAL_MM = 5;

/** Physically meaningful collision pairs; everything else (mating pairs, same-category) is skipped. */
const CHECKED: Record<string, readonly Cat[]> = {
  gpu: ['psu', 'cooler', 'aio_radiator', 'fan_top', 'fan_rear', 'ram'],
  psu: ['cooler', 'aio_radiator', 'fan_top', 'fan_rear', 'ram', 'mobo'],
  cooler: ['ram', 'fan_top', 'fan_rear'],
  ram: ['fan_top', 'fan_rear', 'aio_radiator'],
  aio_radiator: ['mobo', 'fan_rear'],
};

function isCheckedPair(a: MountedVolumeEntry, b: MountedVolumeEntry): boolean {
  if (a.category === b.category) return false;
  if (CHECKED[a.category]?.includes(b.category) || CHECKED[b.category]?.includes(a.category)) return true;
  // Vertical/riser GPU mounts do not mate directly to the board's PCIe slot, so GPU↔mobo overlap is a real clash.
  const gpu = a.category === 'gpu' ? a : b.category === 'gpu' ? b : null;
  const mobo = a.category === 'mobo' ? a : b.category === 'mobo' ? b : null;
  return Boolean(gpu && mobo && gpu.socketId === 'socket_gpu_vertical');
}

const IGNORED_NAME_TOKEN = /(?:^|[^a-z0-9])(led|cable|tube)(?:$|[^a-z0-9])/i;

function isIgnoredMesh(mesh: THREE.Mesh, stopAt: THREE.Object3D): boolean {
  if (mesh.userData.isRgb || IGNORED_NAME_TOKEN.test(mesh.name)) return true;
  for (let n: THREE.Object3D | null = mesh.parent; n && n !== stopAt.parent; n = n.parent) {
    if (n.userData.isRgb || IGNORED_NAME_TOKEN.test(n.name)) return true;
    if (n === stopAt) break;
  }
  return false;
}

function subBoxes(entry: MountedVolumeEntry): THREE.Box3[] {
  if (entry.socketId === 'socket_cpu') return [];
  entry.root.updateWorldMatrix(true, true);
  const out: THREE.Box3[] = [];
  entry.root.traverse(node => {
    if (!(node instanceof THREE.Mesh) || !node.visible || isIgnoredMesh(node, entry.root)) return;
    let hidden = false;
    for (let n: THREE.Object3D | null = node.parent; n && n !== entry.root.parent; n = n.parent) {
      if (!n.visible) { hidden = true; break; }
    }
    if (hidden) return;
    const box = new THREE.Box3().setFromObject(node);
    if (!box.isEmpty()) out.push(box);
  });
  return out;
}

function format(kind: VolumetricInterferenceItem['kind'], a: string, b: string, mm: number): string {
  return kind === 'part-part'
    ? `체적 간섭: ${a} ↔ ${b} (${mm.toFixed(1)}mm 겹침)`
    : `케이스 돌출: ${a} (외곽 ${mm.toFixed(1)}mm 초과)`;
}

export function analyzeVolumetricInterferences(
  entries: readonly MountedVolumeEntry[],
  caseBox?: THREE.Box3 | null,
): VolumetricInterferenceItem[] {
  const boxes = entries.map(subBoxes);
  const items: VolumetricInterferenceItem[] = [];

  for (let i = 0; i < entries.length; i++) {
    for (let j = i + 1; j < entries.length; j++) {
      const a = entries[i];
      const b = entries[j];
      if (!isCheckedPair(a, b)) continue;
      const pair = [a.category, b.category];
      const threshold = pair.includes('mobo') ? MOBO_THRESHOLD_MM
        : pair.includes('ram') && pair.includes('cooler') ? RAM_COOLER_THRESHOLD_MM : DEFAULT_THRESHOLD_MM;
      const merged = new THREE.Box3();
      let best = 0;
      for (const ba of boxes[i]) {
        for (const bb of boxes[j]) {
          const dx = (Math.min(ba.max.x, bb.max.x) - Math.max(ba.min.x, bb.min.x)) * 1000;
          const dy = (Math.min(ba.max.y, bb.max.y) - Math.max(ba.min.y, bb.min.y)) * 1000;
          const dz = (Math.min(ba.max.z, bb.max.z) - Math.max(ba.min.z, bb.min.z)) * 1000;
          if (dx <= 0 || dy <= 0 || dz <= 0) continue;
          const min = Math.min(dx, dy, dz);
          if (min < threshold || dx * dy * dz < MIN_VOLUME_MM3) continue;
          best = Math.max(best, min);
          merged.union(new THREE.Box3(
            new THREE.Vector3(Math.max(ba.min.x, bb.min.x), Math.max(ba.min.y, bb.min.y), Math.max(ba.min.z, bb.min.z)),
            new THREE.Vector3(Math.min(ba.max.x, bb.max.x), Math.min(ba.max.y, bb.max.y), Math.min(ba.max.z, bb.max.z)),
          ));
        }
      }
      if (merged.isEmpty()) continue;
      items.push({
        id: `pp:${a.socketId}|${b.socketId}`,
        kind: 'part-part',
        socketA: a.socketId, socketB: b.socketId,
        categoryA: a.category, categoryB: b.category,
        labelA: a.label, labelB: b.label,
        penetrationMm: best,
        boxMin: merged.min.toArray() as [number, number, number],
        boxMax: merged.max.toArray() as [number, number, number],
        severity: best >= CRITICAL_MM ? 'critical' : 'warn',
        message: format('part-part', a.label, b.label, best),
      });
    }
  }

  if (caseBox && !caseBox.isEmpty()) {
    const lo = caseBox.min, hi = caseBox.max;
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      const merged = new THREE.Box3();
      let worst = 0;
      for (const bx of boxes[i]) {
        const over = Math.max(
          lo.x - bx.min.x, bx.max.x - hi.x, lo.y - bx.min.y, bx.max.y - hi.y, lo.z - bx.min.z, bx.max.z - hi.z,
        );
        if (over < CASE_TOLERANCE_M) continue;
        worst = Math.max(worst, over);
        // Slab(s) lying outside the shell: clamp inside-part to the overflowing sides only.
        const sides: THREE.Box3[] = [];
        const axes = ['x', 'y', 'z'] as const;
        for (const ax of axes) {
          if (lo[ax] - bx.min[ax] >= CASE_TOLERANCE_M) { const s = bx.clone(); s.max[ax] = lo[ax]; sides.push(s); }
          if (bx.max[ax] - hi[ax] >= CASE_TOLERANCE_M) { const s = bx.clone(); s.min[ax] = hi[ax]; sides.push(s); }
        }
        for (const s of sides) merged.union(s);
      }
      if (merged.isEmpty()) continue;
      const mm = worst * 1000;
      items.push({
        id: `cp:${e.socketId}`,
        kind: 'case-protrusion',
        socketA: e.socketId, socketB: 'case_shell',
        categoryA: e.category, categoryB: 'case_shell',
        labelA: e.label, labelB: '케이스',
        penetrationMm: mm,
        boxMin: merged.min.toArray() as [number, number, number],
        boxMax: merged.max.toArray() as [number, number, number],
        severity: mm >= CRITICAL_MM ? 'critical' : 'warn',
        message: format('case-protrusion', e.label, '', mm),
      });
    }
  }

  return items.sort((x, y) =>
    (x.severity === y.severity ? 0 : x.severity === 'critical' ? -1 : 1) || y.penetrationMm - x.penetrationMm);
}

export function buildInterferenceOverlayGroup(items: readonly VolumetricInterferenceItem[]): THREE.Group {
  const group = new THREE.Group();
  group.name = 'volumetric_interference_overlay';
  for (const item of items) {
    const critical = item.severity === 'critical';
    const min = new THREE.Vector3(...item.boxMin);
    const max = new THREE.Vector3(...item.boxMax);
    const size = max.clone().sub(min);
    const geo = new THREE.BoxGeometry(Math.max(size.x, 1e-4), Math.max(size.y, 1e-4), Math.max(size.z, 1e-4));
    const fill = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({
      color: critical ? 0xff3b30 : 0xf59e0b, transparent: true, opacity: 0.28,
      depthWrite: false, depthTest: false, side: THREE.DoubleSide,
    }));
    fill.renderOrder = 6;
    fill.position.copy(min).add(max).multiplyScalar(0.5);
    fill.name = 'interference_fill:' + item.id;
    fill.userData.interferenceId = item.id;
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({
      color: critical ? 0xff6b6b : 0xfbbf24, transparent: true, opacity: 0.92, depthTest: false,
    }));
    edges.renderOrder = 7;
    edges.position.copy(fill.position);
    edges.name = 'interference_edges:' + item.id;
    group.add(fill, edges);
  }
  return group;
}

export function disposeInterferenceOverlay(group: THREE.Group): void {
  const disposed = new Set<unknown>();
  group.traverse(node => {
    const obj = node as THREE.Mesh;
    if (!obj.geometry && !obj.material) return;
    if (obj.geometry && !disposed.has(obj.geometry)) { obj.geometry.dispose(); disposed.add(obj.geometry); }
    const mats = Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : [];
    for (const m of mats) if (!disposed.has(m)) { m.dispose(); disposed.add(m); }
  });
  group.clear();
}
