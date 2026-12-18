// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SocketPopover } from '../../src/components/SocketPopover';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type {
  BuildSelection, HardwareCatalogItem, MountOptions, SocketMarkerInfo,
} from '../../src/engine/domain/types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const part = (over: Partial<HardwareCatalogItem> & Pick<HardwareCatalogItem, 'id' | 'category'>): HardwareCatalogItem => ({
  name: over.id, brand: 'Brand', subtitle: '', socketId: 's', specs: {}, glbUrl: '/x.glb', ...over,
});
const parts: HardwareCatalogItem[] = [
  part({ id: 'sfx-a', category: 'psu', name: 'Corsair SF750', formFactor: 'SFX' }),
  part({ id: 'sfx-b', category: 'psu', name: 'Cooler Master V850 SFX', formFactor: 'SFX' }),
  part({ id: 'atx-a', category: 'psu', name: 'Seasonic ATX 850', formFactor: 'ATX' }),
  part({ id: 'gpu-a', category: 'gpu', name: 'RTX 4080 SFF' }),
  part({ id: 'fan-a', category: 'fan_top', name: 'Noctua NF-A12x25' }),
  part({ id: 'aio-a', category: 'cooler', name: 'Atmos 240', coolerStyle: 'aio' }),
];
const emptySelection: BuildSelection = { mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null };
const baseOptions: MountOptions = DEFAULT_STUDIO_CONFIG.mountOptions;

const socket = (over: Partial<SocketMarkerInfo>): SocketMarkerInfo => ({
  socketId: 'socket_psu_sfx', category: 'psu', label: '파워 (전면 SFX)', mountInterface: 'psu.sfx.v1',
  compatibleInterfaces: [], occupied: false, mountedPartId: null, mountedPartName: null, isRadiatorSocket: false,
  hasRail: false, screenPos: { x: 400, y: 300 }, ...over,
});

describe('SocketPopover', () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  const onSelectPart = vi.fn();
  const onChangeMountOptions = vi.fn();
  const onClose = vi.fn();

  function render(props: {
    socket: SocketMarkerInfo; selection?: BuildSelection; mountOptions?: Partial<MountOptions>;
    caseId?: 'ncase-m2-round' | 'lp-p8'; width?: number;
  }) {
    act(() => root.render(
      <SocketPopover socket={props.socket} caseId={props.caseId ?? 'ncase-m2-round'} parts={parts}
        selection={props.selection ?? emptySelection} mountOptions={{ ...baseOptions, ...props.mountOptions }}
        viewportWidth={props.width ?? 1200} viewportHeight={800}
        onSelectPart={onSelectPart} onChangeMountOptions={onChangeMountOptions} onClose={onClose} />,
    ));
  }
  const names = () => [...host.querySelectorAll('.socket-part-name')].map((n) => n.textContent);
  const button = (text: string) =>
    [...host.querySelectorAll('button')].find((b) => b.textContent?.includes(text)) as HTMLButtonElement | undefined;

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

  it('lists only parts compatible with the socket interface', () => {
    render({ socket: socket({}) });
    expect(names()).toEqual(['Corsair SF750', 'Cooler Master V850 SFX']);
    expect(host.textContent).toContain('비어 있음');
    expect(host.textContent).toContain('psu.sfx.v1');
  });

  it('filters by search text', () => {
    render({ socket: socket({}) });
    const input = host.querySelector<HTMLInputElement>('input[type="search"]')!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'corsair');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(names()).toEqual(['Corsair SF750']);
  });

  it('selects a part, and sets the PSU position implied by an alternate socket', () => {
    render({ socket: socket({ socketId: 'socket_psu_sfx_side', label: '파워 (측면 SFX)' }) });
    act(() => button('Corsair SF750')!.click());
    expect(onSelectPart).toHaveBeenCalledWith('psu', 'sfx-a', { psuPosition: 'side' });
  });

  it('offers an unmount option and marks the mounted part', () => {
    render({ socket: socket({ occupied: true, mountedPartId: 'sfx-a', mountedPartName: 'Corsair SF750' }),
      selection: { ...emptySelection, psu: 'sfx-a' } });
    expect(host.textContent).toContain('장착됨');
    expect(host.querySelector('.socket-part.active')?.textContent).toContain('Corsair SF750');
    act(() => button('미장착 (탈착)')!.click());
    expect(onSelectPart).toHaveBeenCalledWith('psu', null);
  });

  it('relocates the mounted PSU to the side bracket', () => {
    render({ socket: socket({ socketId: 'socket_psu_sfx_side', label: '파워 (측면 SFX)' }),
      selection: { ...emptySelection, psu: 'sfx-a' } });
    act(() => button('현재 파워를 측면 브래킷으로 이동')!.click());
    expect(onChangeMountOptions).toHaveBeenCalledWith({ psuPosition: 'side' });
  });

  it('relocates a horizontal GPU to the vertical riser socket and back', () => {
    const vertical = socket({ socketId: 'socket_gpu_vertical', category: 'gpu', mountInterface: 'gpu.vertical.v1', label: '그래픽카드 (수직 라이저)' });
    render({ socket: vertical, selection: { ...emptySelection, gpu: 'gpu-a' } });
    expect(names()).toEqual(['RTX 4080 SFF']);
    act(() => button('현재 GPU를 수직 장착(라이저)으로 이동')!.click());
    expect(onChangeMountOptions).toHaveBeenCalledWith({ gpuMountMode: 'vertical' });

    render({ socket: socket({ socketId: 'socket_gpu_pcie', category: 'gpu', mountInterface: 'pcie.x16.v1' }),
      selection: { ...emptySelection, gpu: 'gpu-a' }, mountOptions: { gpuMountMode: 'vertical' } });
    act(() => button('현재 GPU를 수평 직결로 이동')!.click());
    expect(onChangeMountOptions).toHaveBeenCalledWith({ gpuMountMode: 'horizontal' });
  });

  it('routes socket_fan_top_* through per-slot patchFanSlot (direction, rail bounds, detach, pick)', () => {
    const top1 = socket({
      socketId: 'socket_fan_top_1', category: 'fan_top', mountInterface: 'fan.120.v1', label: '상단 팬 #1',
      hasRail: true, railRange: [-25, 25], occupied: true, mountedPartId: 'fan-a',
    });
    render({ socket: top1, selection: { ...emptySelection, fan_top: 'fan-a' },
      mountOptions: { fanSlots: { socket_fan_top_2: { partId: 'fan-a', direction: 'exhaust' } } } });
    // Unified per-slot detach label (no "remove all" for fan zones any more).
    expect(button('미장착 (전체 탈착)')).toBeUndefined();
    expect(button('이 자리 미장착')).toBeDefined();

    const select = host.querySelector<HTMLSelectElement>('select[aria-label="상단 팬 #1"]')!;
    expect(select.value).toBe('exhaust'); // inherits fanTopDirection until overridden
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(select, 'intake');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(onChangeMountOptions).toHaveBeenLastCalledWith({
      fanSlots: { socket_fan_top_2: { partId: 'fan-a', direction: 'exhaust' }, socket_fan_top_1: { direction: 'intake' } },
    });
    expect(onChangeMountOptions).not.toHaveBeenCalledWith({ fanTopDirection: 'intake' });

    const rail = host.querySelector<HTMLInputElement>('input[type="range"]')!;
    expect(rail).not.toBeNull();
    expect(rail.min).toBe('-25');
    expect(rail.max).toBe('25');
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(rail, '12');
      rail.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(onChangeMountOptions).toHaveBeenLastCalledWith({
      fanSlots: { socket_fan_top_2: { partId: 'fan-a', direction: 'exhaust' }, socket_fan_top_1: { railOffsetMm: 12 } },
    });

    act(() => button('이 자리 미장착')!.click());
    expect(onChangeMountOptions).toHaveBeenLastCalledWith({
      fanSlots: { socket_fan_top_2: { partId: 'fan-a', direction: 'exhaust' }, socket_fan_top_1: { partId: null } },
    });
    act(() => button('Noctua NF-A12x25')!.click());
    expect(onChangeMountOptions).toHaveBeenLastCalledWith({
      fanSlots: { socket_fan_top_2: { partId: 'fan-a', direction: 'exhaust' }, socket_fan_top_1: { partId: 'fan-a' } },
    });
    expect(onSelectPart).not.toHaveBeenCalled();
  });

  it('routes socket_fan_rear_* through per-slot patchFanSlot and hides the rail without hasRail', () => {
    render({
      socket: socket({ socketId: 'socket_fan_rear_1', category: 'fan_rear', mountInterface: 'fan.120.v1', label: '후면 팬 #1',
        hasRail: false, occupied: true, mountedPartId: 'fan-a' }),
      selection: { ...emptySelection, fan_rear: 'fan-a' },
      mountOptions: { fanSlots: { socket_fan_rear_1: { direction: 'intake' } } },
    });
    // A fan socket without `hasRail` must not display the rail slider even on M2.
    expect(host.querySelector('input[type="range"]')).toBeNull();
    const select = host.querySelector<HTMLSelectElement>('select[aria-label="후면 팬 #1"]')!;
    expect(select.value).toBe('intake'); // per-slot override wins over fanRearDirection
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(select, 'exhaust');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(onChangeMountOptions).toHaveBeenLastCalledWith({ fanSlots: { socket_fan_rear_1: { direction: 'exhaust' } } });
    act(() => button('이 자리 미장착')!.click());
    expect(onChangeMountOptions).toHaveBeenLastCalledWith({ fanSlots: { socket_fan_rear_1: { direction: 'intake', partId: null } } });
    expect(onSelectPart).not.toHaveBeenCalled();
  });

  it('keeps the PSU flip inline option on non-fan sockets', () => {
    render({ socket: socket({}), selection: { ...emptySelection, psu: 'sfx-a' } });
    act(() => host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click());
    expect(onChangeMountOptions).toHaveBeenCalledWith({ psuFlip: true });
  });

  it('keeps RAM "remove all" and cooler orientation options on non-fan sockets', () => {
    render({
      socket: socket({ socketId: 'socket_ram_1', category: 'ram', mountInterface: 'dimm.ddr5.v1', label: '램 #1', occupied: true, mountedPartId: 'ram-a' }),
      selection: { ...emptySelection, ram: 'ram-a' },
    });
    act(() => button('미장착 (전체 탈착)')!.click());
    expect(onSelectPart).toHaveBeenCalledWith('ram', null);
    expect(onChangeMountOptions).not.toHaveBeenCalled();

    render({
      socket: socket({ socketId: 'socket_cpu', category: 'cooler', mountInterface: 'cpu.am5.v1', label: 'CPU 쿨러', occupied: true, mountedPartId: 'aio-a' }),
      selection: { ...emptySelection, cooler: 'aio-a' },
    });
    const hose = host.querySelector<HTMLSelectElement>('.socket-options select')!;
    expect(hose).not.toBeNull();
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(hose, '90');
      hose.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(onChangeMountOptions).toHaveBeenLastCalledWith({ aioHoseOrientationDeg: 90 });
  });

  it('disables standalone fan_top picking when an AIO cooler is active', () => {
    render({
      socket: socket({ socketId: 'socket_fan_top_1', category: 'fan_top', mountInterface: 'fan.120.v1', label: '상단 팬 #1' }),
      selection: { ...emptySelection, cooler: 'aio-a' },
    });
    expect(host.querySelector('.socket-info-banner')?.textContent).toContain('AIO 라디에이터');
    expect(host.querySelector('.socket-part-list')).toBeNull();
  });

  it('closes on Escape and via the close button, and docks as a sheet on mobile', () => {
    render({ socket: socket({}) });
    act(() => { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); });
    expect(onClose).toHaveBeenCalledTimes(1);
    act(() => host.querySelector<HTMLButtonElement>('.socket-popover-close')!.click());
    expect(onClose).toHaveBeenCalledTimes(2);
    render({ socket: socket({}), width: 400 });
    expect(host.querySelector('.socket-popover.sheet')).not.toBeNull();
  });

  it('clamps the popover inside the viewport', () => {
    render({ socket: socket({ screenPos: { x: 1190, y: 790 } }) });
    const el = host.querySelector<HTMLElement>('.socket-popover')!;
    expect(parseFloat(el.style.left) + 308).toBeLessThanOrEqual(1200);
    expect(parseFloat(el.style.top)).toBeGreaterThanOrEqual(8);
  });
});
