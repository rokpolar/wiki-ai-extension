// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  extractSocketFrames,
  gpuSocketFrames,
  MOUNT_INTERFACES,
  socketAcceptsInterface,
  type SocketFrame,
} from '../../src/engine/assembly/matingSystem';
import { planMounts } from '../../src/engine/assembly/hardwareMounter';
import { syncSocketAnchors, type SocketAnchorHost } from '../../src/engine/assembly/socketManager';
import { chooseMount } from '../../src/engine/assembly/variableMounting';
import { computeNextRotateSpec, findSnapTargetsForSocket } from '../../src/engine/assembly/partManipulationRules';
import { MountControls } from '../../src/components/MountControls';
import { SocketPopover } from '../../src/components/SocketPopover';
import { PartsSidebar } from '../../src/components/studio/PartsSidebar';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import { HARDWARE_CATALOG } from '../../src/engine/domain/hardwareCatalog';
import { parseInitialStateFromUrl, sanitizeMountOptions } from '../../src/utils/studioConfig';
import { loadModel } from './datum-scene';
import type { BuildSelection, MountOptions, SocketMarkerInfo } from '../../src/engine/domain/types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function makeFrame(name: string, pos: [number, number, number], extras: Partial<SocketFrame> = {}): SocketFrame {
  return {
    name,
    mountInterface: MOUNT_INTERFACES.gpu,
    compatibleInterfaces: [],
    spineFactor: 0,
    extraTravel: [0, 0, 0],
    position: new THREE.Vector3(...pos),
    quaternion: new THREE.Quaternion(),
    ...extras,
  };
}

describe('multi-GPU socket architecture & riser-only layouts', () => {
  it('suppresses board socket_gpu_pcie when a case defines a displaced riser socket (e.g. G.SKILL Z5i)', () => {
    const riserPos = new THREE.Vector3(0.045, 0.125, 0.055);
    const riserQuat = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, Math.PI / 2));
    const caseFrames = new Map<string, SocketFrame>([
      ['socket_mobo_itx', makeFrame('socket_mobo_itx', [-0.008, 0.068, -0.08], { mountInterface: MOUNT_INTERFACES.mobo })],
      ['socket_gpu_riser', makeFrame('socket_gpu_riser', [riserPos.x, riserPos.y, riserPos.z], {
        mountInterface: MOUNT_INTERFACES.gpu,
        quaternion: riserQuat,
        label: '후면 라이저',
      })],
    ]);
    const host: SocketAnchorHost = {
      sockets: new Map(),
      socketRoot: new THREE.Group(),
      caseNodes: [],
      mountOptions: DEFAULT_STUDIO_CONFIG.mountOptions,
      currentSpineDeltaX: 0,
      caseSocketFrames: caseFrames,
      boardSocketFrames: new Map([
        ['socket_gpu_pcie', makeFrame('socket_gpu_pcie', [0.0885, 0.00864, 0.159])],
      ]),
      layoutDirty: false,
      refreshSocketOverlay: vi.fn(),
    };
    syncSocketAnchors(host);
    // Board's direct PCIe slot is NOT injected on top of the case's riser GPU socket.
    expect([...host.sockets.keys()]).toContain('socket_gpu_riser');
    expect([...host.sockets.keys()]).not.toContain('socket_gpu_pcie');
    const riserAnchor = host.sockets.get('socket_gpu_riser')!;
    expect(riserAnchor.anchor.position.distanceTo(riserPos)).toBeLessThan(1e-6);
    expect(riserAnchor.anchor.quaternion.angleTo(riserQuat)).toBeLessThan(1e-6);
  });

  it('selects among 2+ direct pcie.x16.v1 GPU sockets via gpuSocketId without requiring an external adapter', () => {
    const frames = new Map<string, SocketFrame>([
      ['socket_gpu_pcie', makeFrame('socket_gpu_pcie', [0.06, 0.1, -0.08], { label: '기본 수평' })],
      ['socket_gpu_vertical', makeFrame('socket_gpu_vertical', [0.01, 0.05, -0.08], { label: '수직 라이저' })],
      ['socket_gpu_rear_riser', makeFrame('socket_gpu_rear_riser', [-0.04, 0.14, 0.04], { label: '후면 라이저' })],
    ]);
    expect(gpuSocketFrames(frames).map((f) => f.name)).toEqual([
      'socket_gpu_pcie', 'socket_gpu_rear_riser', 'socket_gpu_vertical',
    ]);
    const gpuItem = HARDWARE_CATALOG.find((p) => p.category === 'gpu')!;

    const explicit = chooseMount(frames, gpuItem, MOUNT_INTERFACES.gpu, {
      ...DEFAULT_STUDIO_CONFIG.mountOptions,
      gpuSocketId: 'socket_gpu_rear_riser',
    });
    expect(explicit).toEqual({ socketId: 'socket_gpu_rear_riser' });

    const directVertical = chooseMount(frames, gpuItem, MOUNT_INTERFACES.gpu, {
      ...DEFAULT_STUDIO_CONFIG.mountOptions,
      gpuMountMode: 'vertical',
    });
    expect(directVertical).toEqual({ socketId: 'socket_gpu_vertical' });

    // Round-trip gpuSocketId through URL & sanitizer
    const raw = sanitizeMountOptions({ gpuSocketId: 'socket_gpu_rear_riser', gpuMountMode: 'horizontal' });
    expect(raw.gpuSocketId).toBe('socket_gpu_rear_riser');
    const { config } = parseInitialStateFromUrl(
      `mountOptions=${encodeURIComponent(JSON.stringify({ gpuSocketId: 'socket_gpu_rear_riser' }))}`,
      () => false,
    );
    expect(config.mountOptions.gpuSocketId).toBe('socket_gpu_rear_riser');
  });

  it('cycles and snaps GPUs across 3 arbitrary socket_gpu_* mounts on any case', () => {
    const gpuItem = HARDWARE_CATALOG.find((p) => p.category === 'gpu')!;
    const sockets = new Map(
      [
        ['socket_gpu_pcie', makeFrame('socket_gpu_pcie', [0.06, 0.1, -0.08], { label: '기본 수평' })],
        ['socket_gpu_rear', makeFrame('socket_gpu_rear', [-0.04, 0.14, 0.04], { label: '후면 라이저' })],
        ['socket_gpu_top', makeFrame('socket_gpu_top', [0.0, 0.22, 0.0], { label: '상단 장착' })],
      ].map(([id, frame]) => {
        const anchor = new THREE.Group();
        anchor.position.copy((frame as SocketFrame).position);
        return [id as string, { anchor, frame: frame as SocketFrame }] as const;
      }),
    );

    const rot = computeNextRotateSpec('gpu', gpuItem, 'community-z5i', DEFAULT_STUDIO_CONFIG.mountOptions, 'socket_gpu_pcie', sockets);
    expect(rot?.patch).toMatchObject({ gpuSocketId: 'socket_gpu_rear' });
    const targets = findSnapTargetsForSocket({
      currentSocketId: 'socket_gpu_pcie',
      category: 'gpu',
      item: gpuItem,
      caseId: 'community-z5i',
      sockets,
      mountOptions: DEFAULT_STUDIO_CONFIG.mountOptions,
      aioActive: false,
    });
    expect(targets.map((t) => t.socketId)).toEqual(['socket_gpu_rear', 'socket_gpu_top']);
    expect(targets.map((t) => t.label)).toEqual(['후면 라이저', '상단 장착']);
  });
});

describe('fan socket recognition & existing case GLB coverage', () => {
  it('derives fan.<size>.v1 compatibility from sizes_mm (even without compatibleInterfaces) and aliases 91mm -> 92mm', () => {
    const root = new THREE.Group();
    const z5iRear = new THREE.Object3D();
    z5iRear.name = 'socket_fan_rear_1';
    z5iRear.userData = {
      role: 'socket',
      mountInterface: 'fan.120.v1',
      zone: 'rear',
      sizes_mm: [120, 140],
      max_thickness_mm: 25,
      default_dir: 'exhaust',
    };
    const legacy91 = new THREE.Object3D();
    legacy91.name = 'socket_fan_rear_2';
    legacy91.userData = {
      role: 'socket',
      mountInterface: 'fan.91.v1',
      zone: 'rear',
      sizes_mm: [91, 120],
      max_thickness_mm: 25,
      default_dir: 'exhaust',
    };
    root.add(z5iRear, legacy91);
    const frames = extractSocketFrames(root);
    expect(socketAcceptsInterface(frames.get('socket_fan_rear_1')!, 'fan.140.v1')).toBe(true);
    expect(socketAcceptsInterface(frames.get('socket_fan_rear_2')!, 'fan.92.v1')).toBe(true);
    expect(socketAcceptsInterface(frames.get('socket_fan_rear_2')!, 'fan.120.v1')).toBe(true);

    // Mounts a 140mm fan onto Z5i's rear_1 socket via planMounts
    const sockets = new Map([...frames].map(([id, frame]) => [id, { id, anchor: new THREE.Group(), frame, basePosition: frame.position.clone() }]));
    const selection: BuildSelection = { mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: 'nf-a14x25' };
    const { mounts, warnings } = planMounts(selection, sockets, frames, DEFAULT_STUDIO_CONFIG.mountOptions, 'G.SKILL Z5i');
    expect(warnings).toEqual([]);
    expect(mounts.map((m) => m.socketId)).toEqual(['socket_fan_rear_1']);
  });

  it('verifies existing case GLBs expose complete GPU and fan mounting locations', async () => {
    const expected: Record<string, { minGpu: number; zones: Record<string, number> }> = {
      'HYTE-X50.glb': { minGpu: 1, zones: { rear: 1, front: 3, side: 3, bottom: 3 } },
      'Define-7.glb': { minGpu: 1, zones: { top: 3, front: 3, bottom: 2, rear: 1 } },
      'Meshify-2.glb': { minGpu: 1, zones: { top: 3, front: 3, bottom: 2, rear: 1 } },
      'North.glb': { minGpu: 1, zones: { top: 2, front: 3, rear: 1 } },
      'North-XL.glb': { minGpu: 1, zones: { top: 3, front: 3, rear: 1 } },
      'M2-Round.glb': { minGpu: 2, zones: { top: 1, side: 2, bottom: 2, rear: 1 } },
      'LP-P8.glb': { minGpu: 2, zones: { top: 1, rear: 2 } },
      'Z20.glb': { minGpu: 1, zones: { top: 2, bottom: 2, rear: 1 } },
      'MCPRUE-Apollo-S-v5.glb': { minGpu: 1, zones: { top: 2, front: 2, bottom: 1, rear: 1 } },
      'MCPRUE-Apollo-SE-Air.glb': { minGpu: 1, zones: { top: 2, front: 1, side: 2, rear: 1 } },
    };
    for (const [file, spec] of Object.entries(expected)) {
      const scene = await loadModel('/models/' + file);
      const frames = extractSocketFrames(scene);
      expect(gpuSocketFrames(frames).length, file).toBeGreaterThanOrEqual(spec.minGpu);
      for (const [zone, count] of Object.entries(spec.zones)) {
        const found = [...frames.keys()].filter((k) => k.startsWith(`socket_fan_${zone}_`));
        expect(found.length, `${file} ${zone}`).toBe(count);
      }
      if (file === 'Z20.glb') {
        expect(frames.get('socket_fan_rear_1')?.mountInterface).toBe('fan.92.v1');
      }
    }
  });
});

describe('UI controls for multi-GPU and all fan zones', () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  beforeEach(() => {
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
  });
  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    vi.clearAllMocks();
  });

  const makeSocketInfo = (over: Partial<SocketMarkerInfo> & Pick<SocketMarkerInfo, 'socketId' | 'category' | 'label'>): SocketMarkerInfo => ({
    mountInterface: 'fan.120.v1',
    compatibleInterfaces: ['fan.120.v1', 'fan.140.v1'],
    occupied: false,
    mountedPartId: null,
    mountedPartName: null,
    isRadiatorSocket: false,
    hasRail: false,
    screenPos: { x: 200, y: 200 },
    ...over,
  });

  it('populates rear fan picker with compatible GLB fans and exposes front/bottom/side fan zone pickers', () => {
    const onFanZoneChange = vi.fn();
    const activeSockets: SocketMarkerInfo[] = [
      makeSocketInfo({ socketId: 'socket_fan_rear_1', category: 'fan_rear', label: '후면 팬 #1' }),
      makeSocketInfo({ socketId: 'socket_fan_front_1', category: 'fan_top', label: '전면 팬 #1' }),
      makeSocketInfo({ socketId: 'socket_fan_front_2', category: 'fan_top', label: '전면 팬 #2' }),
      makeSocketInfo({ socketId: 'socket_fan_bottom_1', category: 'fan_top', label: '하단 팬 #1' }),
      makeSocketInfo({ socketId: 'socket_gpu_pcie', category: 'gpu', label: '기본 수평', mountInterface: 'pcie.x16.v1', compatibleInterfaces: [] }),
      makeSocketInfo({ socketId: 'socket_gpu_riser', category: 'gpu', label: '후면 라이저', mountInterface: 'pcie.x16.v1', compatibleInterfaces: [] }),
    ];
    act(() => root.render(
      <PartsSidebar
        mobileOpen={false}
        collapsed={false}
        onCloseMobile={() => {}}
        onCollapse={() => {}}
        config={DEFAULT_STUDIO_CONFIG}
        selection={{ mobo: null, ram: null, gpu: 'rtx-5090-fe', psu: null, cooler: null, fan_top: null, fan_rear: null }}
        loading={false}
        caseOptions={[]}
        spineModes={[]}
        activeSpineSlot={undefined}
        visibleCategories={['gpu', 'fan_rear']}
        modeledParts={HARDWARE_CATALOG}
        catalogParts={HARDWARE_CATALOG}
        isAioSelected={false}
        activeSockets={activeSockets}
        restoreNotices={[]}
        mountWarnings={[]}
        showParticles={false}
        onParticlesChange={() => {}}
        onDismissNotice={() => {}}
        onCaseSwitch={() => {}}
        onPartChange={() => {}}
        onFanZoneChange={onFanZoneChange}
        patchConfig={() => {}}
      />,
    ));

    // Rear fan picker opens visual modal populated with real GLB fans
    const rearTrigger = host.querySelector<HTMLButtonElement>('button[aria-label="후면 팬"]')!;
    expect(rearTrigger).not.toBeNull();
    act(() => rearTrigger.click());
    const dialog = document.body.querySelector('[role="dialog"]');
    expect(dialog).not.toBeNull();
    expect(dialog!.textContent).toContain('NF-A12x25 PWM');
    expect(dialog!.textContent).toContain('NF-A14x25 G2');

    // Extra fan zones (front, bottom) appear dynamically from activeSockets
    expect(host.querySelector('button[aria-label="전면 팬 (2)"]')).not.toBeNull();
    expect(host.querySelector('button[aria-label="하단 팬"]')).not.toBeNull();

    // Multi-GPU mount selector appears dynamically in MountControls
    const gpuSelect = host.querySelector<HTMLSelectElement>('select[aria-label="GPU 장착"]')!;
    expect(gpuSelect).not.toBeNull();
    expect([...gpuSelect.options].map((o) => o.textContent)).toEqual(['기본 수평', '후면 라이저']);
  });

  it('allows switching between 2+ arbitrary GPU sockets in MountControls and SocketPopover', () => {
    const onChange = vi.fn();
    const gpuSockets: SocketMarkerInfo[] = [
      makeSocketInfo({ socketId: 'socket_gpu_pcie', category: 'gpu', label: '기본 수평', mountInterface: 'pcie.x16.v1', compatibleInterfaces: [], occupied: true, mountedPartId: 'rtx-5090-fe' }),
      makeSocketInfo({ socketId: 'socket_gpu_riser', category: 'gpu', label: '후면 라이저', mountInterface: 'pcie.x16.v1', compatibleInterfaces: [] }),
    ];
    act(() => root.render(
      <MountControls
        caseId="community-z5i"
        selection={{ mobo: null, ram: null, gpu: 'rtx-5090-fe', psu: null, cooler: null, fan_top: null, fan_rear: null }}
        sfx={false}
        aio={false}
        gpuSockets={gpuSockets}
        value={DEFAULT_STUDIO_CONFIG.mountOptions}
        onChange={onChange}
      />,
    ));
    const select = host.querySelector<HTMLSelectElement>('select[aria-label="GPU 장착"]')!;
    expect(select).not.toBeNull();
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(select, 'socket_gpu_riser');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ gpuSocketId: 'socket_gpu_riser' }));

    const onPatch = vi.fn();
    act(() => root.render(
      <SocketPopover
        socket={gpuSockets[1]}
        gpuSockets={gpuSockets}
        caseId="community-z5i"
        parts={HARDWARE_CATALOG}
        selection={{ mobo: null, ram: null, gpu: 'rtx-5090-fe', psu: null, cooler: null, fan_top: null, fan_rear: null }}
        mountOptions={DEFAULT_STUDIO_CONFIG.mountOptions}
        viewportWidth={1200}
        viewportHeight={800}
        onSelectPart={() => {}}
        onChangeMountOptions={onPatch}
        onClose={() => {}}
      />,
    ));
    const relocateBtn = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('후면 라이저'))!;
    expect(relocateBtn).toBeDefined();
    act(() => relocateBtn.click());
    expect(onPatch).toHaveBeenCalledWith(expect.objectContaining({ gpuSocketId: 'socket_gpu_riser' }));
  });
});
