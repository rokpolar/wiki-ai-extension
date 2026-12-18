import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { HARDWARE_CATALOG } from '../../src/engine/hardwareCatalog';
import {
  SOCKET_PIN_COLORS,
  SocketOverlayManager,
  formatSocketLabel,
  isPartCompatibleWithSocket,
  type SocketPinState,
} from '../../src/engine/socketOverlay';
import type { HardwareCatalogItem, SocketMarkerInfo } from '../../src/engine/types';

type SocketSpec = Pick<SocketMarkerInfo, 'socketId' | 'category' | 'mountInterface' | 'compatibleInterfaces' | 'isRadiatorSocket'>;
const sock = (socketId: string, category: SocketSpec['category'], mountInterface: string, extra: Partial<SocketSpec> = {}): SocketSpec =>
  ({ socketId, category, mountInterface, compatibleInterfaces: [], isRadiatorSocket: false, ...extra });

const part = (over: Partial<HardwareCatalogItem> & Pick<HardwareCatalogItem, 'category'>): HardwareCatalogItem => ({
  id: 'p', name: 'p', brand: 'b', subtitle: '', socketId: 's', specs: {}, ...over,
});

describe('formatSocketLabel', () => {
  it('names the datum sockets in Korean', () => {
    expect(formatSocketLabel('socket_mobo_itx', 'lp-p8')).toBe('메인보드');
    expect(formatSocketLabel('socket_gpu_pcie', 'lp-p8')).toBe('그래픽카드 (PCIe)');
    expect(formatSocketLabel('socket_gpu_vertical', 'ncase-m2-round')).toBe('그래픽카드 (수직 라이저)');
    expect(formatSocketLabel('socket_psu_sfx', 'ncase-m2-round')).toBe('파워 (전면 SFX)');
    expect(formatSocketLabel('socket_psu_sfx_side', 'ncase-m2-round')).toBe('파워 (측면 SFX)');
    expect(formatSocketLabel('socket_psu_atx', 'ncase-m2-round')).toBe('파워 (ATX 브래킷)');
    expect(formatSocketLabel('socket_psu_flex', 'lp-p8')).toBe('파워 (Flex ATX)');
    expect(formatSocketLabel('socket_cooler_cpu', 'lp-p8')).toBe('CPU 쿨러');
    expect(formatSocketLabel('socket_rad_top', 'ncase-m2-round')).toBe('AIO 라디에이터');
    expect(formatSocketLabel('socket_dimm_2', 'lp-p8')).toBe('RAM 슬롯 #2');
    expect(formatSocketLabel('socket_fan_rear_1', 'lp-p8')).toBe('후면 팬 #1');
  });

  it('calls top fans bottom fans on the FormD T1', () => {
    expect(formatSocketLabel('socket_fan_top_1', 'formd-t1')).toBe('하단 팬 #1');
    expect(formatSocketLabel('socket_fan_top_3', 'ncase-m2-round')).toBe('상단 팬 #3');
  });

  it('falls back to the category for community sockets', () => {
    expect(formatSocketLabel('socket_dimm_extra', 'lp-p8')).toBe('RAM 슬롯');
    expect(formatSocketLabel('socket_weird', 'lp-p8')).toBe('weird');
  });
});

describe('isPartCompatibleWithSocket', () => {
  const sfx = part({ category: 'psu', formFactor: 'SFX' });
  const atx = part({ category: 'psu', formFactor: 'ATX' });
  const aio = part({ category: 'cooler', coolerStyle: 'aio' });
  const air = part({ category: 'cooler', coolerStyle: 'tower' });
  const gpu = part({ category: 'gpu' });

  it('matches category and interface', () => {
    const socket = sock('socket_psu_sfx', 'psu', 'psu.sfx.v1');
    expect(isPartCompatibleWithSocket(sfx, socket)).toBe(true);
    expect(isPartCompatibleWithSocket(atx, socket)).toBe(false);
    expect(isPartCompatibleWithSocket(gpu, socket)).toBe(false);
  });

  it('accepts SFX PSUs on the ATX bracket through the official adapter', () => {
    const socket = sock('socket_psu_atx', 'psu', 'psu.atx.v1');
    expect(isPartCompatibleWithSocket(sfx, socket)).toBe(true);
    expect(isPartCompatibleWithSocket(atx, socket)).toBe(true);
  });

  it('only accepts AIO coolers on radiator sockets', () => {
    const rad = sock('socket_rad_top', 'cooler', 'rad.240.v1', { isRadiatorSocket: true });
    expect(isPartCompatibleWithSocket(aio, rad)).toBe(true);
    expect(isPartCompatibleWithSocket(air, rad)).toBe(false);
  });

  it('accepts PCIe GPUs on the vertical riser socket', () => {
    expect(isPartCompatibleWithSocket(gpu, sock('socket_gpu_vertical', 'gpu', 'gpu.vertical.v1'))).toBe(true);
    expect(isPartCompatibleWithSocket(gpu, sock('socket_gpu_pcie', 'gpu', 'pcie.x16.v1'))).toBe(true);
  });

  it('filters the real catalog sensibly including mountInterface aliases', () => {
    const sfxSocket = sock('socket_psu_sfx', 'psu', 'psu.sfx.v1');
    const psus = HARDWARE_CATALOG.filter((p) => p.category === 'psu');
    expect(psus.some((p) => isPartCompatibleWithSocket(p, sfxSocket))).toBe(true);

    // Real catalog parts using expansion GLB aliases must be accepted just like matingSystem.socketAcceptsInterface.
    const proart = HARDWARE_CATALOG.find((p) => p.id === 'proart-4080s')!;
    const nhL9a = HARDWARE_CATALOG.find((p) => p.id === 'nh-l9a-am5')!;
    const axp53 = HARDWARE_CATALOG.find((p) => p.id === 'axp90-x53-black')!;
    expect(isPartCompatibleWithSocket(proart, sock('socket_gpu_pcie', 'gpu', 'pcie.x16.v1'))).toBe(true);
    expect(isPartCompatibleWithSocket(proart, sock('socket_gpu_vertical', 'gpu', 'gpu.vertical.v1'))).toBe(true);
    expect(isPartCompatibleWithSocket(nhL9a, sock('socket_cooler_cpu', 'cooler', 'cooler.cpu.v1'))).toBe(true);
    expect(isPartCompatibleWithSocket(axp53, sock('socket_cooler_cpu', 'cooler', 'cooler.cpu.v1'))).toBe(true);
  });
});

describe('SocketOverlayManager', () => {
  const pin = (socketId: string, over: Partial<SocketPinState> = {}): SocketPinState => ({
    socketId, position: new THREE.Vector3(0.1, 0.05, 0), occupied: false, hasInterference: false, ...over,
  });
  const ringColor = (m: SocketOverlayManager, id: string) =>
    ((m.getMarker(id)!.children[0] as THREE.Mesh).material as THREE.MeshBasicMaterial).color.getHexString();

  it('creates, updates and removes markers while skipping socket_cpu', () => {
    const m = new SocketOverlayManager();
    m.sync([pin('socket_gpu_pcie'), pin('socket_cpu'), pin('socket_dimm_1')]);
    expect(m.markerCount).toBe(2);
    expect(m.hasMarker('socket_cpu')).toBe(false);
    m.sync([pin('socket_gpu_pcie', { position: new THREE.Vector3(1, 2, 3) })]);
    expect(m.markerCount).toBe(1);
    expect(m.getMarker('socket_gpu_pcie')!.position.toArray()).toEqual([1, 2, 3]);
    m.dispose();
  });

  it('colors markers by state', () => {
    const m = new SocketOverlayManager();
    const hex = (c: string) => c.slice(1);
    m.sync([
      pin('socket_a'), pin('socket_b', { occupied: true }), pin('socket_c', { occupied: true, hasInterference: true }),
      pin('socket_d', { selected: true }), pin('socket_e', { hovered: true }),
    ]);
    expect(ringColor(m, 'socket_a')).toBe(hex(SOCKET_PIN_COLORS.empty));
    expect(ringColor(m, 'socket_b')).toBe(hex(SOCKET_PIN_COLORS.occupied));
    expect(ringColor(m, 'socket_c')).toBe(hex(SOCKET_PIN_COLORS.interference));
    expect(ringColor(m, 'socket_d')).toBe(hex(SOCKET_PIN_COLORS.active));
    expect(m.getMarker('socket_d')!.scale.x).toBeCloseTo(1.32);
    expect(m.getMarker('socket_e')!.scale.x).toBeCloseTo(1.32);
    expect(m.getMarker('socket_a')!.scale.x).toBe(1);
    m.dispose();
  });

  it('picks the nearest hit sphere by raycast', () => {
    const m = new SocketOverlayManager();
    m.sync([
      pin('near', { position: new THREE.Vector3(0, 0, 0) }),
      pin('far', { position: new THREE.Vector3(0, 0, -1) }),
    ]);
    const ray = new THREE.Raycaster(new THREE.Vector3(0, 0, 2), new THREE.Vector3(0, 0, -1));
    expect(m.pick(ray)).toBe('near');
    expect(m.pick(new THREE.Raycaster(new THREE.Vector3(5, 5, 2), new THREE.Vector3(0, 0, -1)))).toBeNull();
    m.root.visible = false;
    expect(m.pick(ray)).toBeNull();
    m.dispose();
  });

  it('billboards rings to the camera and disposes every resource', () => {
    const m = new SocketOverlayManager();
    m.sync([pin('socket_gpu_pcie')]);
    const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(0.3, 0.7, 0));
    m.updateBillboards(q);
    expect(m.getMarker('socket_gpu_pcie')!.children[0].quaternion.angleTo(q)).toBeLessThan(1e-6);

    const geometries: THREE.BufferGeometry[] = [];
    const materials: THREE.Material[] = [];
    m.root.traverse((o) => {
      if (o instanceof THREE.Mesh) { geometries.push(o.geometry); materials.push(o.material as THREE.Material); }
    });
    let disposed = 0;
    for (const o of [...geometries, ...materials]) o.addEventListener('dispose', () => { disposed++; });
    m.dispose();
    expect(new Set([...geometries, ...materials]).size).toBe(disposed);
    expect(m.markerCount).toBe(0);
  });
});
