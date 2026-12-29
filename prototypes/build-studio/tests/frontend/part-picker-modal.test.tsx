// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PartsSidebar, type PartsSidebarProps } from '../../src/components/studio/PartsSidebar';
import { translateCategory } from '../../src/i18n';
import { HARDWARE_CATALOG } from '../../src/engine/domain/hardwareCatalog';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { BuildSelection, SocketMarkerInfo, StudioConfig } from '../../src/engine/domain/types';

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

function baseSelection(): BuildSelection {
  return {
    mobo: 'rog-b850i',
    ram: 'trident-z5-rgb',
    gpu: 'rtx-5090-fe',
    psu: 'sf1000',
    cooler: 'axp90-x47-cu',
    fan_top: 'nf-a12x25-brown',
    fan_rear: null,
  };
}

function makeFrontSocket(id: string): SocketMarkerInfo {
  return {
    socketId: id,
    category: 'fan_top',
    label: '전면 팬 #1',
    mountInterface: 'fan.120.v1',
    compatibleInterfaces: ['fan.120.v1'],
    occupied: false,
    mountedPartId: null,
    mountedPartName: null,
    isRadiatorSocket: false,
    hasRail: false,
    screenPos: { x: 0, y: 0 },
  };
}

describe('PartPickerModal via PartsSidebar', () => {
  let host: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    document.body.innerHTML = '';
  });

  const renderSidebar = (over: Partial<PartsSidebarProps> = {}, configOver: Partial<StudioConfig> = {}) => {
    const props: PartsSidebarProps = {
      mobileOpen: false,
      collapsed: false,
      onCloseMobile: () => {},
      onCollapse: () => {},
      config: { ...DEFAULT_STUDIO_CONFIG, ...configOver },
      selection: baseSelection(),
      loading: false,
      caseOptions: [],
      spineModes: [],
      activeSpineSlot: undefined,
      visibleCategories: ['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top'],
      modeledParts: HARDWARE_CATALOG,
      catalogParts: HARDWARE_CATALOG,
      isAioSelected: false,
      activeSockets: [makeFrontSocket('socket_fan_front_1')],
      restoreNotices: [],
      mountWarnings: [],
      showParticles: false,
      onParticlesChange: () => {},
      onDismissNotice: () => {},
      onCaseSwitch: () => {},
      onPartChange: () => {},
      onFanZoneChange: () => {},
      patchConfig: () => {},
      ...over,
    };
    act(() => root.render(<PartsSidebar {...props} />));
  };

  it('opens a visual modal on clicking a part trigger, filters by style & search, and selects a cooler', () => {
    const onPartChange = vi.fn();
    const onCatalogOpen = vi.fn();
    renderSidebar({ onPartChange, onCatalogOpen });

    const coolerTrigger = host.querySelector<HTMLButtonElement>('button[aria-label="CPU 쿨러"]')!;
    expect(coolerTrigger).not.toBeNull();
    expect(coolerTrigger.getAttribute('aria-haspopup')).toBe('dialog');
    expect(coolerTrigger.textContent).toContain('AXP90-X47 Full Copper');

    act(() => coolerTrigger.click());
    expect(onCatalogOpen).toHaveBeenCalledTimes(1);

    const dialog = document.body.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(dialog).not.toBeNull();
    expect(dialog.getAttribute('aria-label')).toContain('CPU 쿨러');

    // Filter to AIO liquid coolers via pill
    const aioPill = [...dialog.querySelectorAll<HTMLButtonElement>('.filter-pill')].find((b) =>
      b.textContent?.includes('AIO'),
    )!;
    expect(aioPill).not.toBeNull();
    act(() => aioPill.click());

    const cardsAfterAio = [...dialog.querySelectorAll<HTMLButtonElement>('.case-picker-card')];
    expect(cardsAfterAio.length).toBeGreaterThan(0);
    expect(cardsAfterAio.every((c) => !c.textContent?.includes('AXP90-X47'))).toBe(true);

    // Search within filtered list and pick a card
    const input = dialog.querySelector<HTMLInputElement>('input[type="search"]')!;
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(input, 'Atmos');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const atmosCard = [...dialog.querySelectorAll<HTMLButtonElement>('.case-picker-card')].find((c) =>
      c.textContent?.includes('MasterLiquid 240 Atmos'),
    )!;
    expect(atmosCard).not.toBeNull();
    act(() => atmosCard.click());

    expect(onPartChange).toHaveBeenCalledWith('cooler', expect.stringContaining('cm-atmos-240'));
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();
  });

  it('detaches an installed part via the remove button and closes on Escape', () => {
    const onPartChange = vi.fn();
    renderSidebar({ onPartChange });

    const gpuTrigger = host.querySelector<HTMLButtonElement>(`button[aria-label="${translateCategory('gpu', 'ko')}"]`)!;
    act(() => gpuTrigger.click());
    const dialog = document.body.querySelector<HTMLElement>('[role="dialog"]')!;
    const removeBtn = dialog.querySelector<HTMLButtonElement>('.part-picker-detach-btn')!;
    expect(removeBtn).not.toBeNull();
    act(() => removeBtn.click());
    expect(onPartChange).toHaveBeenCalledWith('gpu', '');
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();

    // Open again and dismiss via Escape
    act(() => gpuTrigger.click());
    expect(document.body.querySelector('[role="dialog"]')).not.toBeNull();
    act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    });
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();
  });

  it('opens the modal for extra fan zones and calls onFanZoneChange', () => {
    const onFanZoneChange = vi.fn();
    renderSidebar({ onFanZoneChange });

    const frontTrigger = host.querySelector<HTMLButtonElement>('button[aria-label="전면 팬"]')!;
    expect(frontTrigger).not.toBeNull();
    act(() => frontTrigger.click());

    const dialog = document.body.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(dialog).not.toBeNull();
    const fanCard = [...dialog.querySelectorAll<HTMLButtonElement>('.case-picker-card')].find((c) =>
      c.textContent?.includes('NF-A12x25 PWM'),
    )!;
    expect(fanCard).not.toBeNull();
    act(() => fanCard.click());

    expect(onFanZoneChange).toHaveBeenCalledWith('front', 'nf-a12x25-brown');
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();
  });
});
