// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PartsSidebar, type PartsSidebarProps } from '../../src/components/studio/PartsSidebar';
import { SocketPopover } from '../../src/components/SocketPopover';
import { UNIVERSAL_FAN_COOLER_FINISHES } from '../../src/engine/domain/partFinishes';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type {
  CaseFinishSpec, HardwareCatalogItem, SocketMarkerInfo, StudioConfig,
} from '../../src/engine/domain/types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const finish = (id: string, label: string, over: Partial<CaseFinishSpec> = {}): CaseFinishSpec => ({
  id, label, swatchHex: '#112233', albedoHex: '#112233', secondaryHex: '#ddeeff', railHex: '#112233',
  metalness: 0.2, roughness: 0.5, isTwoTone: false, ...over,
});
const part = (over: Partial<HardwareCatalogItem> & Pick<HardwareCatalogItem, 'id' | 'category'>) => ({
  name: over.id, brand: 'Test', subtitle: '', glbUrl: `/models/${over.id}.glb`,
  mountInterface: 'fan.120.v1', ...over,
}) as HardwareCatalogItem;

const cooler = part({
  id: 'cooler-multi', category: 'cooler', mountInterface: 'cooler.test.v1', defaultFinish: 'black',
  finishes: [finish('white', 'White'), finish('black', 'Black'), finish('duo', 'Duo', { isTwoTone: true })],
});
const explicitFan = part({
  id: 'fan-explicit', category: 'fan_top', finishes: [finish('brown', 'Brown'), finish('chromax', 'Chromax')],
});
const plainFan = part({ id: 'fan-plain', category: 'fan_top' });
const singleFinishFan = part({
  id: 'fan-single', category: 'fan_top', defaultFinish: 'matte-black', finishes: [finish('matte-black', 'Black')],
});
const gpu = part({ id: 'gpu-plain', category: 'gpu', mountInterface: 'pcie.x16.v1' });
const parts = [cooler, explicitFan, plainFan, singleFinishFan, gpu];

const socket = (socketId: string, mountedPartId: string | null): SocketMarkerInfo => ({
  socketId, category: 'fan_top', label: socketId, mountInterface: 'fan.120.v1', compatibleInterfaces: ['fan.120.v1'],
  occupied: mountedPartId !== null, mountedPartId, mountedPartName: mountedPartId, isRadiatorSocket: false,
  hasRail: false, screenPos: { x: 0, y: 0 },
});

describe('part finish swatches', () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  const patchConfig = vi.fn();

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

  const render = (config: Partial<StudioConfig> = {}, over: Partial<PartsSidebarProps> = {}) => act(() => root.render(
    <PartsSidebar
      mobileOpen={false} collapsed={false} onCloseMobile={() => {}} onCollapse={() => {}}
      config={{ ...DEFAULT_STUDIO_CONFIG, ...config }}
      selection={{
        mobo: null, ram: null, gpu: gpu.id, psu: null, cooler: cooler.id, fan_top: explicitFan.id, fan_rear: plainFan.id,
      }}
      loading={false} caseOptions={[]} spineModes={[]} activeSpineSlot={undefined}
      visibleCategories={['mobo', 'gpu', 'cooler', 'fan_top', 'fan_rear']}
      modeledParts={parts} catalogParts={parts} isAioSelected={false}
      activeSockets={[socket('socket_fan_front_1', plainFan.id), socket('socket_fan_front_2', plainFan.id)]}
      restoreNotices={[]} mountWarnings={[]} showParticles={false} onParticlesChange={() => {}}
      onDismissNotice={() => {}} onCaseSwitch={() => {}} onPartChange={() => {}} onFanZoneChange={() => {}}
      patchConfig={patchConfig} {...over}
    />,
  ));
  const row = (label: string) => {
    const found = host.querySelector<HTMLElement>(`.part-swatch-row[role="group"][aria-label="${label} 색상"]`);
    if (!found) throw new Error(`No swatches for ${label}`);
    return found;
  };
  const labels = (label: string) => [...row(label).querySelectorAll('button')].map((b) => b.textContent);
  const active = (label: string) => [...row(label).querySelectorAll('button.active')].map((b) => b.textContent);
  const click = (label: string, name: string) => act(() => {
    [...row(label).querySelectorAll('button')].find((b) => b.textContent === name)!.click();
  });
  const COOLER = 'CPU 쿨러';
  const TOP = '상단 팬';
  const REAR = '후면 팬';
  const FRONT = '전면 팬 (2)';

  it('offers explicit or universal finishes with the native one active, and nothing for other parts', () => {
    render();
    expect(labels(COOLER)).toEqual(['White', 'Black', 'Duo']);
    expect(active(COOLER)).toEqual(['Black']);
    expect(active(TOP)).toEqual(['Brown']);
    const universal = ['기본', ...UNIVERSAL_FAN_COOLER_FINISHES.slice(1).map((f) => f.label)];
    for (const label of [REAR, FRONT]) {
      expect(labels(label)).toEqual(universal);
      expect(active(label)).toEqual(['기본']);
    }
    expect(host.querySelectorAll('.part-swatch-row')).toHaveLength(4);
    expect(row(COOLER).querySelector<HTMLElement>('[title="Duo"] .swatch-dot')!.style.background)
      .toContain('linear-gradient');
  });

  it('highlights only the default swatch for a part with a single native finish', () => {
    const selection = {
      mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: singleFinishFan.id, fan_rear: null,
    };
    render({}, { selection });
    expect(labels(TOP)).toEqual(['기본', 'Arctic White', 'Silver']);
    expect(active(TOP)).toEqual(['기본']);
    render({ partFinishes: { fan_top: 'matte-black' } }, { selection });
    expect(active(TOP)).toEqual(['기본']);
    render({ partFinishes: { fan_top: 'arctic-white' } }, { selection });
    expect(active(TOP)).toEqual(['Arctic White']);
  });

  it('highlights the native swatch for an unknown finish id', () => {
    render({ partFinishes: { cooler: 'no-such-finish', fan_rear: 'no-such-finish' } });
    expect(active(COOLER)).toEqual(['Black']);
    expect(active(REAR)).toEqual(['기본']);
  });

  it('lists a restored color the part no longer offers as the active one', () => {
    render({ partFinishes: { fan_top: 'arctic-white', cooler: 'copper-edition' } });
    expect(labels(TOP)).toEqual(['Brown', 'Chromax', 'Arctic White']);
    expect(active(TOP)).toEqual(['Arctic White']);
    expect(active(COOLER)).toEqual(['Copper']);
    click(TOP, 'Chromax');
    expect(patchConfig).toHaveBeenLastCalledWith({ partFinishes: { fan_top: 'chromax', cooler: 'copper-edition' } });
  });

  it('ignores the color of an empty socket in an extra fan zone', () => {
    render({
      mountOptions: {
        ...DEFAULT_STUDIO_CONFIG.mountOptions,
        fanSlots: {
          socket_fan_front_1: { partId: null, finishId: 'matte-black' }, socket_fan_front_2: { finishId: 'arctic-white' },
        },
      },
    });
    expect(active(FRONT)).toEqual(['Arctic White']);
  });

  it('hides top fan colors only when a modeled radiator brings its own fans', () => {
    const topRow = () => host.querySelector('.part-swatch-row[aria-label="라디에이터 팬 색상"]');
    render({}, { isAioSelected: true });
    expect(topRow()).not.toBeNull();
    const catalogParts = parts.map((p) => (p === cooler ? { ...cooler, radiatorGlbUrl: '/models/rad.glb' } : p));
    const withSockets = (activeSockets: SocketMarkerInfo[]) =>
      render({}, { isAioSelected: true, catalogParts, modeledParts: catalogParts, activeSockets });
    const radiator = (id: string, partId: string | null) => ({ ...socket(id, partId), isRadiatorSocket: true });
    withSockets([radiator('socket_rad_top', null), radiator('socket_rad_side', cooler.id)]);
    expect(topRow()).not.toBeNull();
    withSockets([radiator('socket_rad_top', cooler.id)]);
    expect(topRow()).toBeNull();
    withSockets([]);
    expect(topRow()).toBeNull();
    expect(labels(COOLER)).toHaveLength(3);
    render({}, { catalogParts, modeledParts: catalogParts });
    expect(labels(TOP)).toHaveLength(2);
  });

  it('keeps a socket color only while the fan picked in the popover supports it', () => {
    const onChangeMountOptions = vi.fn();
    const open = (finishId: string) => act(() => root.render(
      <SocketPopover
        socket={socket('socket_fan_front_1', plainFan.id)} caseId="ncase-m2-round" parts={parts}
        selection={{ mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null }}
        mountOptions={{
          ...DEFAULT_STUDIO_CONFIG.mountOptions,
          fanSlots: { socket_fan_front_1: { partId: plainFan.id, finishId, direction: 'intake' } },
        }}
        viewportWidth={1200} viewportHeight={800} onSelectPart={() => {}}
        onChangeMountOptions={onChangeMountOptions} onClose={() => {}}
      />,
    ));
    const press = (text: string) => act(() => {
      [...host.querySelectorAll('button')].find((b) => b.textContent?.includes(text))!.click();
    });
    const slot = () => onChangeMountOptions.mock.lastCall![0].fanSlots.socket_fan_front_1;

    open('arctic-white');
    press('fan-explicit');
    expect(slot()).toEqual({ partId: 'fan-explicit', direction: 'intake' });
    press('이 자리 미장착');
    expect(slot()).toEqual({ partId: null, direction: 'intake' });
    open('chromax');
    press('fan-explicit');
    expect(slot()).toEqual({ partId: 'fan-explicit', direction: 'intake', finishId: 'chromax' });
  });

  it('stores a picked finish and drops the entry again for the native one', () => {
    render({ partFinishes: { fan_rear: 'arctic-white' } });
    click(COOLER, 'White');
    expect(patchConfig).toHaveBeenLastCalledWith({ partFinishes: { fan_rear: 'arctic-white', cooler: 'white' } });

    render({ partFinishes: { fan_rear: 'arctic-white', cooler: 'white' } });
    expect(active(COOLER)).toEqual(['White']);
    click(COOLER, 'Black');
    expect(patchConfig).toHaveBeenLastCalledWith({ partFinishes: { fan_rear: 'arctic-white' } });
    click(REAR, '기본');
    expect(patchConfig).toHaveBeenLastCalledWith({ partFinishes: { cooler: 'white' } });
  });

  it('clears per-socket colors in the zone a category pick covers', () => {
    render({
      mountOptions: {
        ...DEFAULT_STUDIO_CONFIG.mountOptions,
        fanSlots: {
          socket_fan_top_1: { finishId: 'chromax' },
          socket_fan_top_2: { finishId: 'chromax', direction: 'intake' },
          socket_fan_front_1: { finishId: 'matte-black' },
        },
      },
    });
    click(TOP, 'Chromax');
    expect(patchConfig).toHaveBeenLastCalledWith({
      partFinishes: { fan_top: 'chromax' },
      mountOptions: {
        ...DEFAULT_STUDIO_CONFIG.mountOptions,
        fanSlots: { socket_fan_top_2: { direction: 'intake' }, socket_fan_front_1: { finishId: 'matte-black' } },
      },
    });
  });

  it('colors every socket of an extra fan zone and prunes empty slots for the native finish', () => {
    render();
    click(FRONT, 'Arctic White');
    const picked = patchConfig.mock.lastCall![0] as Partial<StudioConfig>;
    expect(picked.partFinishes).toBeUndefined();
    expect(picked.mountOptions!.fanSlots).toEqual({
      socket_fan_front_1: { finishId: 'arctic-white' }, socket_fan_front_2: { finishId: 'arctic-white' },
    });

    render({ mountOptions: {
      ...picked.mountOptions!,
      fanSlots: { ...picked.mountOptions!.fanSlots, socket_fan_front_2: { finishId: 'arctic-white', direction: 'exhaust' } },
    } });
    expect(active(FRONT)).toEqual(['Arctic White']);
    click(FRONT, '기본');
    expect(patchConfig.mock.lastCall![0].mountOptions.fanSlots).toEqual({ socket_fan_front_2: { direction: 'exhaust' } });
  });
});
