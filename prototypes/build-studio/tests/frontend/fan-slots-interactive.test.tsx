// @vitest-environment jsdom
import { act, type MutableRefObject } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SocketPopover } from '../../src/components/SocketPopover';
import { PartManipulationBar } from '../../src/components/studio/PartManipulationBar';
import {
  useInteractiveManipulation, type InteractiveManipulationApi,
} from '../../src/hooks/useInteractiveManipulation';
import type { StudioEngine } from '../../src/engine/StudioEngine';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import {
  EMPTY_INTERACTIVE_SNAPSHOT, type InteractiveSnapshot, type SelectedHardwareInfo,
} from '../../src/engine/domain/interactionTypes';
import type {
  BuildSelection, HardwareCatalogItem, MountOptions, SocketMarkerInfo,
} from '../../src/engine/domain/types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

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
  document.body.innerHTML = '';
  vi.clearAllMocks();
});

const button = (text: string) =>
  [...host.querySelectorAll('button')].find((b) => b.textContent?.includes(text)) as HTMLButtonElement | undefined;
const click = (el: HTMLElement | null | undefined) => {
  expect(el).toBeTruthy();
  act(() => el!.click());
};
/** Set a controlled input/select value the way React's change tracking expects. */
function changeValue(el: HTMLInputElement | HTMLSelectElement, value: string) {
  const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  act(() => {
    Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(el, value);
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }));
  });
}

// ---------------------------------------------------------------------------
// PartManipulationBar — live rail slider / reset / locked badge / detach
// ---------------------------------------------------------------------------

const fanSelected = (over: Partial<SelectedHardwareInfo> = {}): SelectedHardwareInfo => ({
  socketId: 'socket_fan_front_1', category: 'fan_top', partId: 'fan-a', partName: '★ Noctua NF-A12x25 ★',
  socketLabel: '전면 팬 #1', pulledOut: false, canRotate: false, rotateLabel: null,
  hasRail: true, railRange: [-120, 120], railOffsetMm: 0, snapTargets: [], ...over,
});
const snap = (selectedPart: SelectedHardwareInfo): InteractiveSnapshot => ({
  ...EMPTY_INTERACTIVE_SNAPSHOT, enabled: true, selectedPart,
});

describe('PartManipulationBar fan rail controls', () => {
  const handlers = {
    onTogglePullOut: vi.fn(), onRotate: vi.fn(), onClearSelection: vi.fn(), onResetAll: vi.fn(),
    onSetFanOffsetMm: vi.fn(), onDetachSelected: vi.fn(),
  };
  const render = (part: SelectedHardwareInfo, over: Partial<typeof handlers> = {}) => act(() => root.render(
    <PartManipulationBar snapshot={snap(part)} {...handlers} {...over} />,
  ));
  const slider = () => host.querySelector<HTMLInputElement>('input[type="range"][aria-label="팬 위치 오프셋"]');
  const zeroButton = () => host.querySelector<HTMLButtonElement>('button.pmb-rail-zero');

  it('renders a live slider bounded by railSafeRange and forwards changes', () => {
    render(fanSelected({ railSafeRange: [-10, 120], railOffsetMm: 0 }));
    const input = slider()!;
    expect(input).not.toBeNull();
    expect(input.min).toBe('-10');
    expect(input.max).toBe('120');
    expect(input.value).toBe('0');
    changeValue(input, '42');
    expect(handlers.onSetFanOffsetMm).toHaveBeenCalledWith(42);
  });

  it('prefers railSafeRange over railRange and falls back to railRange when absent', () => {
    render(fanSelected({ railRange: [-120, 120], railSafeRange: [-10, 120] }));
    expect(slider()!.min).toBe('-10');
    render(fanSelected({ railRange: [-120, 120], railSafeRange: undefined }));
    expect(slider()!.min).toBe('-120');
    expect(slider()!.max).toBe('120');
  });

  it('shows the 0 reset button only when offset ≠ 0 and 0 is inside the safe range', () => {
    render(fanSelected({ railSafeRange: [-10, 120], railOffsetMm: 30 }));
    expect(host.textContent).toContain('위치 30mm');
    const zero = zeroButton()!;
    expect(zero).not.toBeNull();
    expect(zero.getAttribute('title')).toBe('오프셋 0mm로 초기화');
    click(zero);
    expect(handlers.onSetFanOffsetMm).toHaveBeenCalledWith(0);

    render(fanSelected({ railSafeRange: [-10, 120], railOffsetMm: 0 }));
    expect(zeroButton()).toBeNull();

    // 0 is outside the safe range (neighbour fan occupies the origin) → no reset shortcut.
    render(fanSelected({ railSafeRange: [20, 120], railOffsetMm: 40 }));
    expect(slider()).not.toBeNull();
    expect(zeroButton()).toBeNull();
  });

  it('replaces the slider with a read-only locked badge when neighbours leave no room', () => {
    render(fanSelected({ railSafeRange: [0, 0], railOffsetMm: 0 }));
    expect(slider()).toBeNull();
    const badge = host.querySelector<HTMLElement>('.pmb-badge')!;
    expect(badge).not.toBeNull();
    expect(badge.getAttribute('title')).toBe('인접 팬 때문에 이동할 여유가 없습니다');
    expect(badge.textContent).toContain('0mm');
  });

  it('shows a read-only badge (not locked) without an offset handler', () => {
    render(fanSelected({ railSafeRange: [-10, 120], railOffsetMm: 8 }), { onSetFanOffsetMm: undefined });
    expect(slider()).toBeNull();
    const badge = host.querySelector<HTMLElement>('.pmb-badge')!;
    expect(badge.getAttribute('title')).not.toBe('인접 팬 때문에 이동할 여유가 없습니다');
    expect(badge.textContent).toContain('8mm');
  });

  it('P2-4: non-fan rail parts (canSlideRail: false) get a read-only badge, never a dead slider', () => {
    render(fanSelected({
      socketId: 'socket_psu_sfx', category: 'psu', partName: 'Corsair SF750', socketLabel: '파워 (전면 SFX)',
      hasRail: true, canSlideRail: false, railRange: [-30, 30], railSafeRange: [-30, 30], railOffsetMm: 5,
    }));
    expect(slider()).toBeNull();
    expect(zeroButton()).toBeNull();
    const badge = host.querySelector<HTMLElement>('.pmb-badge')!;
    expect(badge).not.toBeNull();
    expect(badge.textContent).toContain('5mm');
    expect(badge.getAttribute('title')).not.toBe('인접 팬 때문에 이동할 여유가 없습니다');

    // A fan with canSlideRail: true (or unset) still gets the live slider.
    render(fanSelected({ canSlideRail: true, railSafeRange: [-10, 120] }));
    expect(slider()).not.toBeNull();
  });

  it('renders 빼기 only when canDetach and a handler are provided', () => {
    render(fanSelected({ canDetach: true }));
    const detach = button('빼기')!;
    expect(detach).toBeDefined();
    expect(detach.getAttribute('title')).toBe('이 자리의 팬 제거');
    click(detach);
    expect(handlers.onDetachSelected).toHaveBeenCalledTimes(1);

    render(fanSelected({ canDetach: false }));
    expect(button('빼기')).toBeUndefined();

    render(fanSelected({ canDetach: true }), { onDetachSelected: undefined });
    expect(button('빼기')).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// SocketPopover — per-slot control across every fan zone
// ---------------------------------------------------------------------------

const part = (over: Partial<HardwareCatalogItem> & Pick<HardwareCatalogItem, 'id' | 'category'>): HardwareCatalogItem => ({
  name: over.id, brand: 'Brand', subtitle: '', socketId: 's', specs: {}, glbUrl: '/x.glb', ...over,
});
const parts: HardwareCatalogItem[] = [
  part({ id: 'fan-a', category: 'fan_top', name: 'Noctua NF-A12x25' }),
  part({ id: 'fan-b', category: 'fan_rear', name: 'Arctic P12' }),
  part({ id: 'aio-a', category: 'cooler', name: 'Atmos 240', coolerStyle: 'aio' }),
];
const emptySelection: BuildSelection = { mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null };
const baseOptions: MountOptions = DEFAULT_STUDIO_CONFIG.mountOptions;

const fanSocket = (over: Partial<SocketMarkerInfo> & Pick<SocketMarkerInfo, 'socketId' | 'label'>): SocketMarkerInfo => ({
  category: 'fan_top', mountInterface: 'fan.120.v1', compatibleInterfaces: [], occupied: false,
  mountedPartId: null, mountedPartName: null, isRadiatorSocket: false, hasRail: false,
  screenPos: { x: 400, y: 300 }, ...over,
});

describe('SocketPopover per-slot fan control (all zones)', () => {
  const onSelectPart = vi.fn();
  const onChangeMountOptions = vi.fn();
  const onClose = vi.fn();

  function render(props: { socket: SocketMarkerInfo; selection?: BuildSelection; mountOptions?: Partial<MountOptions> }) {
    act(() => root.render(
      <SocketPopover socket={props.socket} caseId="ncase-m2-round" parts={parts}
        selection={props.selection ?? emptySelection} mountOptions={{ ...baseOptions, ...props.mountOptions }}
        viewportWidth={1200} viewportHeight={800}
        onSelectPart={onSelectPart} onChangeMountOptions={onChangeMountOptions} onClose={onClose} />,
    ));
  }
  const lastPatch = () => onChangeMountOptions.mock.calls.at(-1)?.[0] as Partial<MountOptions>;
  const banner = () => host.querySelector('.socket-info-banner');

  it('picking a fan on socket_fan_front_1 commits fanSlots only (sidebar fan_top untouched)', () => {
    render({ socket: fanSocket({ socketId: 'socket_fan_front_1', label: '전면 팬 #1' }) });
    expect(host.querySelector('.socket-part-list')).not.toBeNull();
    click(button('Noctua NF-A12x25'));
    expect(onSelectPart).not.toHaveBeenCalled();
    expect(onChangeMountOptions).toHaveBeenCalledTimes(1);
    expect(lastPatch()).toEqual({ fanSlots: { socket_fan_front_1: { partId: 'fan-a' } } });
    expect(lastPatch()).not.toHaveProperty('fanTopDirection');
  });

  it('이 자리 미장착 on an occupied socket_fan_bottom_2 commits partId: null for that slot only', () => {
    render({
      socket: fanSocket({ socketId: 'socket_fan_bottom_2', label: '하단 팬 #2', occupied: true, mountedPartId: 'fan-a' }),
      selection: { ...emptySelection, fan_top: 'fan-a' },
      mountOptions: { fanSlots: { socket_fan_bottom_1: { partId: 'fan-b' }, socket_fan_bottom_2: { partId: 'fan-a' } } },
    });
    expect(button('미장착 (전체 탈착)')).toBeUndefined();
    click(button('이 자리 미장착'));
    expect(onSelectPart).not.toHaveBeenCalled();
    const fanSlots = lastPatch().fanSlots!;
    expect(fanSlots.socket_fan_bottom_2.partId).toBeNull();
    expect(fanSlots.socket_fan_bottom_1).toEqual({ partId: 'fan-b' });
  });

  it('changes the per-slot direction on socket_fan_side_1 (default intake → exhaust)', () => {
    render({
      socket: fanSocket({ socketId: 'socket_fan_side_1', label: '측면 팬 #1', occupied: true, mountedPartId: 'fan-a' }),
      mountOptions: { fanSlots: { socket_fan_side_1: { partId: 'fan-a' } } },
    });
    const select = host.querySelector<HTMLSelectElement>('select[aria-label="측면 팬 #1"]')!;
    expect(select).not.toBeNull();
    expect(select.value).toBe('intake');
    changeValue(select, 'exhaust');
    expect(onSelectPart).not.toHaveBeenCalled();
    expect(lastPatch()).toEqual({ fanSlots: { socket_fan_side_1: { partId: 'fan-a', direction: 'exhaust' } } });
  });

  it('slides socket_fan_front_2 along its rail and commits fanSlots.railOffsetMm', () => {
    render({
      socket: fanSocket({
        socketId: 'socket_fan_front_2', label: '전면 팬 #2', occupied: true, mountedPartId: 'fan-a',
        hasRail: true, railRange: [-120, 120],
      }),
      mountOptions: { fanSlots: { socket_fan_front_2: { partId: 'fan-a', railOffsetMm: 10 } } },
    });
    expect(host.textContent).toContain('팬 위치 오프셋 (10 mm)');
    const rail = host.querySelector<HTMLInputElement>('input[type="range"][aria-label="팬 레일 이동"]')!;
    expect(rail.min).toBe('-120');
    expect(rail.max).toBe('120');
    expect(rail.value).toBe('10');
    changeValue(rail, '-36');
    expect(lastPatch()).toEqual({ fanSlots: { socket_fan_front_2: { partId: 'fan-a', railOffsetMm: -36 } } });
    // Global (legacy top-rail) offset must not be touched by a per-slot slide.
    expect(lastPatch()).not.toHaveProperty('fanRailOffsetMm');
  });

  it('P1-1: bounds the slot rail slider by railSafeRange and disables it when locked', () => {
    const occupiedFront = (over: Partial<SocketMarkerInfo>) => fanSocket({
      socketId: 'socket_fan_front_1', label: '전면 팬 #1', occupied: true, mountedPartId: 'fan-a',
      hasRail: true, railRange: [-120, 120], ...over,
    });
    const rail = () => host.querySelector<HTMLInputElement>('input[type="range"][aria-label="팬 레일 이동"]')!;

    render({ socket: occupiedFront({ railSafeRange: [0, 60], railOffsetMm: -40 }),
      mountOptions: { fanSlots: { socket_fan_front_1: { partId: 'fan-a', railOffsetMm: -40 } } } });
    expect(rail().min).toBe('0');
    expect(rail().max).toBe('60');
    expect(rail().value).toBe('0'); // stale -40 clamped into the safe range
    expect(rail().disabled).toBe(false);
    changeValue(rail(), '30');
    expect(lastPatch()).toEqual({ fanSlots: { socket_fan_front_1: { partId: 'fan-a', railOffsetMm: 30 } } });

    render({ socket: occupiedFront({ railSafeRange: [0, 0], railOffsetMm: 0 }) });
    expect(rail().disabled).toBe(true);
    expect(rail().getAttribute('title')).toBe('인접 팬 때문에 이동할 여유가 없습니다');
  });

  it('P1-5: socket_fan_top_1 direction/offset/detach only touch fanSlots.socket_fan_top_1', () => {
    const mountOptions: Partial<MountOptions> = {
      fanTopDirection: 'exhaust', fanRailOffsetMm: 7,
      fanSlots: {
        socket_fan_top_1: { partId: 'fan-a' },
        socket_fan_top_2: { partId: 'fan-b', direction: 'exhaust', railOffsetMm: -5 },
      },
    };
    const top1 = fanSocket({
      socketId: 'socket_fan_top_1', label: '상단 팬 #1', occupied: true, mountedPartId: 'fan-a',
      hasRail: true, railRange: [-30, 30],
    });
    render({ socket: top1, selection: { ...emptySelection, fan_top: 'fan-a' }, mountOptions });
    const top2Before = { partId: 'fan-b', direction: 'exhaust', railOffsetMm: -5 };
    const assertOnlyTop1 = (expectedTop1: Record<string, unknown>) => {
      const patch = lastPatch();
      expect(Object.keys(patch)).toEqual(['fanSlots']);
      expect(patch).not.toHaveProperty('fanTopDirection');
      expect(patch).not.toHaveProperty('fanRailOffsetMm');
      expect(patch.fanSlots!.socket_fan_top_2).toEqual(top2Before);
      expect(patch.fanSlots!.socket_fan_top_1).toEqual(expectedTop1);
    };

    // Inherited global offset (top zone) is shown until the slot gets its own value.
    const rail = host.querySelector<HTMLInputElement>('input[type="range"][aria-label="팬 레일 이동"]')!;
    expect(rail.value).toBe('7');

    const select = host.querySelector<HTMLSelectElement>('select[aria-label="상단 팬 #1"]')!;
    expect(select.value).toBe('exhaust');
    changeValue(select, 'intake');
    assertOnlyTop1({ partId: 'fan-a', direction: 'intake' });

    changeValue(rail, '-12');
    assertOnlyTop1({ partId: 'fan-a', railOffsetMm: -12 });

    click(button('이 자리 미장착'));
    assertOnlyTop1({ partId: null });
    expect(onSelectPart).not.toHaveBeenCalled();

    // The individual override is reflected back in the select value.
    render({ socket: top1, selection: { ...emptySelection, fan_top: 'fan-a' },
      mountOptions: { ...mountOptions, fanSlots: { ...mountOptions.fanSlots, socket_fan_top_1: { partId: 'fan-a', direction: 'intake' } } } });
    expect(host.querySelector<HTMLSelectElement>('select[aria-label="상단 팬 #1"]')!.value).toBe('intake');
  });

  it('keeps front/bottom/side slots pickable with an AIO, while top stays AIO-blocked', () => {
    const aioSelection = { ...emptySelection, cooler: 'aio-a' };
    for (const [socketId, label] of [
      ['socket_fan_front_1', '전면 팬 #1'],
      ['socket_fan_bottom_1', '하단 팬 #1'],
      ['socket_fan_side_1', '측면 팬 #1'],
    ] as const) {
      render({ socket: fanSocket({ socketId, label }), selection: aioSelection });
      expect(banner()).toBeNull();
      expect(host.querySelector('.socket-part-list')).not.toBeNull();
      onChangeMountOptions.mockClear();
      click(button('Arctic P12'));
      expect(lastPatch()).toEqual({ fanSlots: { [socketId]: { partId: 'fan-b' } } });
    }
    expect(onSelectPart).not.toHaveBeenCalled();

    render({ socket: fanSocket({ socketId: 'socket_fan_top_1', label: '상단 팬 #1' }), selection: aioSelection });
    expect(banner()?.textContent).toContain('AIO 라디에이터');
    expect(host.querySelector('.socket-part-list')).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// useInteractiveManipulation — fan offset / detach routing to the engine
// ---------------------------------------------------------------------------

describe('useInteractiveManipulation fan actions', () => {
  const engine = {
    setInteractiveMode: vi.fn(),
    setSelectedFanRailOffsetMm: vi.fn(),
    detachSelectedInteractivePart: vi.fn(),
  };
  const engineRef = { current: engine as unknown as StudioEngine } as MutableRefObject<StudioEngine | null>;
  let api: InteractiveManipulationApi;

  function Harness() {
    api = useInteractiveManipulation({ engineRef, comparing: false, loading: false, sandboxPreviewActive: false });
    return null;
  }

  it('routes setFanOffsetMm and detachSelected to the engine', () => {
    act(() => root.render(<Harness />));
    act(() => api.setFanOffsetMm(24));
    expect(engine.setSelectedFanRailOffsetMm).toHaveBeenCalledTimes(1);
    expect(engine.setSelectedFanRailOffsetMm).toHaveBeenCalledWith(24);
    act(() => api.detachSelected());
    expect(engine.detachSelectedInteractivePart).toHaveBeenCalledTimes(1);
    expect(engine.detachSelectedInteractivePart).toHaveBeenCalledWith();
  });

  it('is a no-op when the engine ref is empty', () => {
    const emptyRef = { current: null } as MutableRefObject<StudioEngine | null>;
    let local: InteractiveManipulationApi | undefined;
    function EmptyHarness() {
      local = useInteractiveManipulation({ engineRef: emptyRef, comparing: false, loading: false, sandboxPreviewActive: false });
      return null;
    }
    act(() => root.render(<EmptyHarness />));
    expect(() => act(() => { local!.setFanOffsetMm(5); local!.detachSelected(); })).not.toThrow();
    expect(engine.setSelectedFanRailOffsetMm).not.toHaveBeenCalled();
    expect(engine.detachSelectedInteractivePart).not.toHaveBeenCalled();
  });
});
