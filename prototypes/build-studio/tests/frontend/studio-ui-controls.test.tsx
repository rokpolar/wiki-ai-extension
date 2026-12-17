// @vitest-environment jsdom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MountControls } from '../../src/components/MountControls';
import { PartQuickLinks } from '../../src/components/PartQuickLinks';
import { PowerRgbControls } from '../../src/components/PowerRgbControls';
import { cloneRgbConfig, DEFAULT_STUDIO_CONFIG } from '../../src/engine/presets';
import { SearchableSelect } from '../../src/components/SearchableSelect';
import { CASE_REGISTRY } from '../../src/engine/caseRegistry';
import { HARDWARE_CATALOG } from '../../src/engine/hardwareCatalog';
import { parseInitialStateFromUrl, sanitizeRestoredStudioConfig } from '../../src/utils/studioConfig';

describe('SearchableSelect', () => {
  const options = [
    { value: 'p8', label: 'LP-P8', brand: 'Laopeng', subtitle: '14.7L direct' },
    { value: 't1', label: 'T1 V2.1', brand: 'FormD', subtitle: '9.95L sandwich', searchText: 'two-tone' },
  ];
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  function Picker({ empty = false }: { empty?: boolean }) {
    const [value, setValue] = useState(empty ? '' : 'p8');
    return <SearchableSelect ariaLabel="케이스" value={value} onChange={setValue}
      options={empty ? [] : options} allowEmpty emptyStateText="등록된 3D 모델 없음" />;
  }

  const trigger = () => host.querySelector<HTMLButtonElement>('button')!;
  const search = () => host.querySelector<HTMLInputElement>('input[type="search"]')!;
  const optionLabels = () => Array.from(host.querySelectorAll('[role="option"]'), (option) =>
    option.querySelector('span > span')?.textContent);
  const press = (key: string) => act(() => {
    (search() ?? trigger()).dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
  });

  const filter = (query: string) => act(() => {
    const input = search();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, query);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
    host = document.createElement('div');
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  });

  it('shows the M2 rail and adapter controls, then switches to the native DAN riser and hose selector', () => {
    const onChange = vi.fn();
    const render = (caseId: 'ncase-m2-round' | 'dan-a4-h2o') => act(() => root.render(
      <MountControls caseId={caseId} value={DEFAULT_STUDIO_CONFIG.mountOptions}
        selection={CASE_REGISTRY[caseId].defaultSelection} aio={caseId === 'dan-a4-h2o'} sfx onChange={onChange}/>
    ));
    render('ncase-m2-round');
    expect(host.textContent).toContain('팬 레일 이동');
    const psu = host.querySelector<HTMLSelectElement>('[aria-label="PSU 위치"]')!;
    act(() => {
      psu.value = 'atx-adapter';
      psu.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(onChange).toHaveBeenCalledWith({ ...DEFAULT_STUDIO_CONFIG.mountOptions, psuPosition: 'atx-adapter' });
    render('dan-a4-h2o');
    expect(host.textContent).toContain('샌드위치 기본 라이저');
    expect(host.querySelector('[aria-label="PSU 위치"]')).toBeNull();
    expect(host.querySelectorAll('[aria-label="AIO 호스 방향"] option')).toHaveLength(4);
  });

  it('opens, focuses search and matches tokens across brand, label, subtitle and aliases', () => {
    act(() => root.render(<Picker />));
    expect(trigger().textContent).toContain('LP-P8');
    expect(trigger().textContent).toContain('2');
    act(() => trigger().click());
    expect(document.activeElement).toBe(search());
    expect(optionLabels()).toEqual(['미장착', 'LP-P8', 'T1 V2.1']);

    filter('fOrMd T1 SANDWICH two-tone');
    expect(optionLabels()).toEqual(['T1 V2.1']);
    press('ArrowDown');
    expect(search().getAttribute('aria-activedescendant')).toBeTruthy();
    press('Enter');
    expect(trigger().textContent).toContain('T1 V2.1');
    expect(document.activeElement).toBe(trigger());
  });

  it('selects 미장착 and closes on Escape or an outside pointer press', () => {
    act(() => root.render(<Picker />));
    act(() => trigger().click());
    press('ArrowUp');
    expect(search().getAttribute('aria-activedescendant')).toBe(host.querySelectorAll('[role="option"]')[2].id);
    press('ArrowDown');
    press('Enter');
    expect(trigger().textContent).toContain('미장착');

    press('ArrowDown');
    press('Escape');
    expect(search()).toBeNull();
    expect(document.activeElement).toBe(trigger());

    act(() => trigger().click());
    act(() => {
      document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    });
    expect(trigger().getAttribute('aria-expanded')).toBe('false');
  });

  it('shows the empty catalog message and keeps 미장착 available', () => {
    act(() => root.render(<Picker empty />));
    expect(trigger().textContent).toContain('미장착');
    act(() => trigger().click());
    expect(optionLabels()).toEqual(['미장착']);
    expect(host.querySelector('[role="status"]')?.textContent).toBe('등록된 3D 모델 없음');
  });
});

describe('power, RGB, and wiki links', () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
    host = document.createElement('div');
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  });

  it('toggles system power and switches unified RGB to per-part colors', () => {
    const onPower = vi.fn();
    const onRgb = vi.fn();
    act(() => root.render(
      <PowerRgbControls
        powerOn
        rgbEnabled
        rgb={cloneRgbConfig()}
        onPower={onPower}
        onRgbEnabled={() => {}}
        onRgb={onRgb}
      />,
    ));
    expect(host.textContent).toContain('시스템 전원 ON');
    expect(host.textContent).not.toContain('케이스 외부');
    const power = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('시스템 전원'))!;
    act(() => power.click());
    expect(onPower).toHaveBeenCalledWith(false);

    const individual = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('부품별 개별 제어'))!;
    act(() => individual.click());
    expect(onRgb).toHaveBeenCalledWith(expect.objectContaining({ mode: 'individual' }));
    act(() => root.render(
      <PowerRgbControls
        powerOn
        rgbEnabled
        rgb={cloneRgbConfig({ ...cloneRgbConfig(), mode: 'individual' })}
        onPower={onPower}
        onRgbEnabled={() => {}}
        onRgb={onRgb}
      />,
    ));
    expect(host.textContent).toContain('통합 동기화');
    expect(host.textContent).toContain('케이스 외부');
    expect(host.textContent).toContain('시스템 팬');
    expect(host.querySelector('[aria-label="RGB 밝기"]')).toBeTruthy();
    expect(host.querySelector('[aria-label="Ice Cyan"]')).toBeTruthy();
    expect(host.querySelector('input[type="color"]')).toBeTruthy();
  });

  it('never renders a wiki link for generic models or parts without a wiki article', () => {
    const labels = () => [...host.querySelectorAll('a')].map((link) => link.textContent);
    act(() => root.render(<PartQuickLinks isGeneric wikiUrl="https://sffwiki.org/index.php/Foo" wikiTitle="Foo" filterTemplate="x" />));
    expect(labels()).toEqual(['필터 비교 ↗']);
    act(() => root.render(<PartQuickLinks isGeneric wikiTitle={null} />));
    expect(labels()).toEqual(['필터 비교 ↗']);
    act(() => root.render(<PartQuickLinks wikiUrl={null} wikiTitle={null} filterTemplate="y" />));
    expect(labels()).toEqual(['필터 비교 ↗']);
    act(() => root.render(<PartQuickLinks wikiUrl="javascript:alert(1)" wikiTitle=" " />));
    expect(labels()).toEqual(['필터 비교 ↗']);
  });

  it('links a selected part to SFFWiki and the filter extension', () => {
    act(() => root.render(<PartQuickLinks wikiTitle="DAN A4-H2O" filterTemplate="sfx-air" />));
    const links = [...host.querySelectorAll('a')];
    expect(links.map((link) => link.textContent)).toEqual(['위키 ↗', '필터 비교 ↗']);
    expect(links[0].getAttribute('href')).toBe('https://sffwiki.org/index.php/DAN_A4-H2O');
    expect(links[1].getAttribute('href')).toBe('/filter-extension/?group=sfx-air');
  });
});

describe('deployed studio configuration', () => {
  it.each(['studio', 'airflow'])('loads legacy %s mode as assembly', (mode) => {
    expect(sanitizeRestoredStudioConfig({ viewMode: mode }, 'lp-p8').viewMode).toBe('assemble');
    const { config, angle } = parseInitialStateFromUrl(`?mode=${mode}&open=1`, () => false);
    expect(config).toMatchObject({ viewMode: 'assemble', sidePanelOpen: true, caseOpacity: 1 });
    expect(angle).toBeNull();
  });

  it('preserves GLB-backed part deep links, including models from the API catalog', () => {
    const cooler = HARDWARE_CATALOG.find((item) => item.id === 'axp90-x47-cu')!;
    expect(parseInitialStateFromUrl('?part=axp90-x47-cu', () => false).selection.cooler).toBe(cooler.id);
    expect(parseInitialStateFromUrl('?part=nh-l9a-am5', () => false).selection.cooler).toBe('nh-l9a-am5');
    expect(parseInitialStateFromUrl('?part=community-cooler', () => false, [
      ...HARDWARE_CATALOG,
      { ...cooler, id: 'community-cooler' },
    ]).selection.cooler).toBe('community-cooler');
  });

  it.each(Object.values(CASE_REGISTRY))('$id defaults use GLB parts for their slots', ({ defaultSelection }) => {
    for (const [category, id] of Object.entries(defaultSelection)) {
      if (id === null) continue;
      const part = HARDWARE_CATALOG.find((item) => item.id === id && item.category === category);
      expect(part?.glbUrl, `${category}: ${id}`).toBeTruthy();
    }
  });
});
