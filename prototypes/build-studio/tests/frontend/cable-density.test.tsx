// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StudioControlsSidebar } from '../../src/components/studio/StudioControlsSidebar';
import { CABLE_STYLES } from '../../src/engine/assembly/cableStyles';
import { CABLE_DENSITIES, isCableDensity, resolveCableDensity, syncCablePatch } from '../../src/engine/domain/cableDensity';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { StudioConfig } from '../../src/engine/domain/types';
import { StudioProvider, createStudioState } from '../../src/state/studioStore';
import { en } from '../../src/i18n/en';
import { ko } from '../../src/i18n/ko';
import { parseInitialStateFromUrl, sanitizeRestoredStudioConfig, syncCableParams } from '../../src/utils/studioConfig';
import { createHeadlessStudioEngine } from './studioEngineFixture';

describe('cable density', () => {
  it('defaults to essential with cables on', () => {
    expect(DEFAULT_STUDIO_CONFIG).toMatchObject({ cableDensity: 'essential', showPowerCables: true });
    expect(CABLE_DENSITIES).toEqual(['off', 'essential', 'full']);
    expect(['full', 'dense', null, 3].map(isCableDensity)).toEqual([true, false, false, false]);
  });

  it('reads configs written before the density existed', () => {
    expect(resolveCableDensity({})).toBe('essential');
    expect(resolveCableDensity({ showPowerCables: true })).toBe('essential');
    expect(resolveCableDensity({ showPowerCables: false })).toBe('off');
    expect(resolveCableDensity({ showPowerCables: false, cableDensity: 'full' })).toBe('off');
  });

  it.each([
    [{ cableDensity: 'full' }, { cableDensity: 'full', showPowerCables: true }],
    [{ cableDensity: 'off' }, { cableDensity: 'off', showPowerCables: false }],
    [{ showPowerCables: false }, { cableDensity: 'off', showPowerCables: false }],
    [{ showPowerCables: true }, { cableDensity: 'essential', showPowerCables: true }],
    [{ showPowerCables: false, cableDensity: 'essential' }, { cableDensity: 'off', showPowerCables: false }],
    [{ showPowerCables: true, cableDensity: 'off' }, { cableDensity: 'off', showPowerCables: false }],
  ] as [Partial<StudioConfig>, Partial<StudioConfig>][])('keeps the boolean in step for %j', (patch, expected) => {
    expect(syncCablePatch(DEFAULT_STUDIO_CONFIG, patch)).toEqual(expected);
  });

  it('keeps full when the legacy switch is set again, and returns to essential from off', () => {
    expect(syncCablePatch({ showPowerCables: true, cableDensity: 'full' }, { showPowerCables: true }).cableDensity).toBe('full');
    expect(syncCablePatch({ showPowerCables: false, cableDensity: 'off' }, { showPowerCables: true }).cableDensity).toBe('essential');
    const unrelated = { exposure: 1 };
    expect(syncCablePatch(DEFAULT_STUDIO_CONFIG, unrelated)).toBe(unrelated);
  });

  it('restores saved builds in both formats', () => {
    const restore = (raw: Record<string, unknown>) => {
      const { cableDensity, showPowerCables } = { ...DEFAULT_STUDIO_CONFIG, ...sanitizeRestoredStudioConfig(raw) };
      return [cableDensity, showPowerCables];
    };
    expect(restore({ showPowerCables: false })).toEqual(['off', false]);
    expect(restore({ showPowerCables: true })).toEqual(['essential', true]);
    expect(restore({ cableDensity: 'full', showPowerCables: true })).toEqual(['full', true]);
    expect(restore({ cableDensity: 'off' })).toEqual(['off', false]);
    expect(restore({ cableDensity: 'everything' })).toEqual(['essential', true]);
    expect(restore({})).toEqual(['essential', true]);
    for (const cableStyle of Object.keys(CABLE_STYLES)) expect(sanitizeRestoredStudioConfig({ cableStyle })).toMatchObject({ cableStyle });
    expect(sanitizeRestoredStudioConfig({ cableStyle: 'toString' })).not.toHaveProperty('cableStyle');
  });
});

describe('cable settings in a link', () => {
  it('round trips only explicit millimetres, leaving unknown and malformed values out', () => {
    const url = new URL('https://example.org/?showPowerCables=false&lang=en');
    const cableLengthsMm = { atx24: 312, '12v2x6': 430 };
    const config = { ...DEFAULT_STUDIO_CONFIG, cableStudy: true, cableLengthsMm };
    syncCableParams(url, config);
    expect(url.searchParams.has('showPowerCables')).toBe(false);
    expect(url.searchParams.get('lang')).toBe('en');
    expect(parseInitialStateFromUrl(url.search).config).toMatchObject({ cableStudy: true, cableLengthsMm, cableDensity: 'essential' });
    syncCableParams(url, { ...config, cableLengthsMm: {} });
    expect(url.searchParams.has('cableLengthsMm')).toBe(false);
    expect(parseInitialStateFromUrl('?cableLengthsMm=oops').config.cableLengthsMm).toEqual({});
    expect(sanitizeRestoredStudioConfig({ cableLengthsMm: {
      eps8: 420, atx24: Infinity, pcie8: '500', '12v2x6': -1, unknown: 500,
    } }, 'lp-p8')).toEqual({ cableLengthsMm: { eps8: 420 } });
    url.search = '?build=saved';
    syncCableParams(url, config);
    expect(url.search).toEqual('?build=saved');
  });
  it('restores the stock cable option independently of density and ignores malformed flags', () => {
    expect(parseInitialStateFromUrl('?cableStudy=1', () => false).config.cableStudy).toBe(true);
    expect(parseInitialStateFromUrl('?cableStudy=0', () => false).config.cableStudy).toBe(false);
    expect(sanitizeRestoredStudioConfig({ cableStudy: true }, 'lp-p8')).toEqual({ cableStudy: true });
    expect(sanitizeRestoredStudioConfig({ cableStudy: 'false' }, 'lp-p8')).toEqual({});
  });
  const open = (search: string) => {
    const { cableDensity, showPowerCables, cableStyle } = parseInitialStateFromUrl(search, () => false).config;
    return [cableDensity, showPowerCables, cableStyle];
  };
  it.each([
    ['?showPowerCables=false', ['off', false, 'carbon-black']],
    ['?showPowerCables=0', ['off', false, 'carbon-black']],
    ['?showPowerCables=true', ['essential', true, 'carbon-black']],
    ['?showPowerCables=1', ['essential', true, 'carbon-black']],
    ['?cableDensity=off', ['off', false, 'carbon-black']],
    ['?cableDensity=full&cableStyle=silver-plated', ['full', true, 'silver-plated']],
    ['?cableDensity=full&showPowerCables=false', ['full', true, 'carbon-black']],
    ['?cableDensity=off&showPowerCables=1', ['off', false, 'carbon-black']],
    ['?cableDensity=dense&cableStyle=constructor&showPowerCables=maybe', ['essential', true, 'carbon-black']],
    ['?cableDensity=dense&showPowerCables=0', ['off', false, 'carbon-black']],
    ['', ['full', true, 'carbon-black']],
    ['?tier=mobile', ['essential', true, 'carbon-black']],
    ['?build=saved', ['essential', true, 'carbon-black']],
    ['?cableDensity=essential', ['essential', true, 'carbon-black']],
  ])('%s', (search, expected) => expect(open(search)).toEqual(expected));
});

describe('density in the engine', () => {
  const engineWith = (config: Partial<StudioConfig> = {}, fields: Record<string, unknown> = {}) => {
    const rebuildPowerCables = vi.fn();
    const { engine } = createHeadlessStudioEngine({ config, rebuildPowerCables, invalidate: vi.fn(), markShadowDirty: vi.fn(), ...fields });
    return { engine, rebuildPowerCables, config: () => (engine as unknown as { config: StudioConfig }).config };
  };

  it('normalises either field and rebuilds only on a real change', () => {
    const { engine, rebuildPowerCables, config } = engineWith();
    engine.updateConfig({ showPowerCables: false });
    expect(config()).toMatchObject({ cableDensity: 'off', showPowerCables: false });
    engine.updateConfig({ cableDensity: 'off' });
    expect(rebuildPowerCables).toHaveBeenCalledTimes(1);
    engine.updateConfig({ cableDensity: 'full' });
    expect(config()).toMatchObject({ cableDensity: 'full', showPowerCables: true });
    engine.updateConfig({ cableStyle: 'pure-white' });
    expect(rebuildPowerCables).toHaveBeenCalledTimes(3);
    const cableStudy = !config().cableStudy;
    engine.updateConfig({ cableStudy });
    engine.updateConfig({ cableStudy });
    expect(rebuildPowerCables).toHaveBeenCalledTimes(4);
  });

  it('routes only once per committed override, and drops overrides when loading an older build', () => {
    const { engine, rebuildPowerCables } = engineWith({ cableStudy: false });
    engine.updateConfig({ cableLengthsMm: { atx24: 310 } });
    expect(rebuildPowerCables).not.toHaveBeenCalled();
    engine.updateConfig({ cableStudy: true });
    engine.updateConfig({ cableLengthsMm: { eps8: 475, atx24: 315 } });
    engine.updateConfig({ cableLengthsMm: { atx24: 315, eps8: 475 } });
    expect(rebuildPowerCables).toHaveBeenCalledTimes(2);
    engine.updateConfig({ cableLengthsMm: DEFAULT_STUDIO_CONFIG.cableLengthsMm });
    expect(rebuildPowerCables).toHaveBeenCalledTimes(3);
  });

  it('hides desk cables when exploded, comparing, isolated or off a desk preset, and swaps the modelled-in riser', () => {
    const externalCableRoot = new THREE.Group();
    const placeholder = new THREE.Group().add(new THREE.Mesh());
    let peers = false;
    let displaced = false;
    const { engine } = engineWith({ cableDensity: 'full', preset: 'dark-gaming' }, {
      externalCableRoot,
      caseNodes: [{ object: new THREE.Group(), basePosition: new THREE.Vector3(), userHidden: false }],
      riserSwaps: new Map([[placeholder.children[0], null]]), untrimmed: new Map(),
      comparison: { hasPeers: () => peers, getPeers: () => [] },
      interactiveController: { hasDisplacedParts: () => displaced },
      isolatedUuid: null, spineAnimating: false, aioTubesDirty: false,
    });
    const e = engine as unknown as Record<string, any>;
    e.comparison = { hasPeers: () => peers, getPeers: () => [] };
    e.interactiveController = { hasDisplacedParts: () => displaced };
    const sync = () => { e.syncCableVisibility(); return [e.cableRoot.visible, externalCableRoot.visible, placeholder.children[0].visible]; };
    expect(sync()).toEqual([true, true, false]);
    e.currentExplode = .5;
    expect(sync()).toEqual([false, false, true]);
    e.currentExplode = 0;
    displaced = true;
    expect(sync()).toEqual([false, false, true]);
    displaced = false;
    peers = true;
    expect(sync()).toEqual([true, false, false]);
    peers = false;
    for (const patch of [{ preset: 'white-studio' }, { preset: 'dark-gaming', cableDensity: 'essential' }]) {
      e.config = { ...e.config, ...patch };
      expect(sync()).toEqual([true, false, false]);
    }
    e.config = { ...e.config, cableDensity: 'off', showPowerCables: false };
    expect(sync()).toEqual([false, false, true]);
    expect(placeholder.visible).toBe(true);
  });
});

describe('sidebar control', () => {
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

  it('offers off / essential / full and patches both fields', () => {
    const patchConfig = vi.fn();
    act(() => root.render(
      <StudioProvider initialState={createStudioState({ config: DEFAULT_STUDIO_CONFIG, selection: getCaseDefinition('lp-p8').defaultSelection })}>
        <StudioControlsSidebar activeCaseDef={getCaseDefinition('lp-p8')} patchConfig={patchConfig} onChooseTier={vi.fn()} />
      </StudioProvider>,
    ));
    const button = (id: 'off' | 'essential' | 'full') => Array.from(host.querySelectorAll('button'))
      .find(b => [ko, en].some(dict => b.title === (dict as Record<string, string>)[`studio.cableDensity.${id}Hint`]))!;
    expect(button('essential').getAttribute('aria-pressed')).toBe('true');
    act(() => button('full').click());
    act(() => button('off').click());
    expect(patchConfig.mock.calls).toEqual([
      [{ cableDensity: 'full', showPowerCables: true }], [{ cableDensity: 'off', showPowerCables: false }],
    ]);
    expect(host.querySelectorAll('.cable-style-grid button')).toHaveLength(6);
    const toggle = Array.from(host.querySelectorAll('label'))
      .find(label => [ko, en].some(dict => label.title === dict['studio.cableStudyHint']))!;
    act(() => toggle.querySelector('input')!.click());
    expect(patchConfig).toHaveBeenLastCalledWith({ cableStudy: !DEFAULT_STUDIO_CONFIG.cableStudy });
  });

  it('separates the committed report from edits and rejects invalid lengths without rerouting', () => {
    const patchConfig = vi.fn();
    const config = { ...DEFAULT_STUDIO_CONFIG, cableStudy: true, cableLengthsMm: { eps8: 425 } };
    const def = getCaseDefinition('lp-p8');
    const selection = { ...def.defaultSelection, psu: 'sf1000' };
    const render = (comparing = false) => act(() => root.render(
      <StudioProvider initialState={createStudioState({ config, selection })}>
        <StudioControlsSidebar activeCaseDef={def} patchConfig={patchConfig} onChooseTier={vi.fn()} comparing={comparing}
          powerReport={[
            { name: 'a', connector: 'atx24', status: 'matched', targetMm: 300, routedMm: 299 },
            { name: 'b', connector: 'pcie8', status: 'overrun', targetMm: 400, routedMm: 426 },
            { name: 'c', connector: 'pcie8', status: 'unstored', targetMm: 400, routedMm: 250 },
            { name: 'd', connector: 'eps8', status: 'omitted', targetMm: 425 },
          ]} />
      </StudioProvider>,
    ));
    render();
    const panel = host.querySelector('.cable-lengths')!;
    expect(panel.querySelector('summary')!.textContent).toContain('1/4');
    expect(panel.querySelector('[data-status="overrun"]')!.textContent).toContain('26 mm');
    expect(panel.querySelector('[data-status="unstored"]')!.textContent).toContain('150 mm');
    expect(panel.querySelector('[data-status="omitted"]')!.textContent).toContain('EPS');
    expect(panel.textContent).toContain('#2');
    const input = panel.querySelector<HTMLInputElement>('input[name="atx24"]')!;
    expect(input.placeholder).toBe('300');
    const change = (value: string) => act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const apply = panel.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    for (const bad of ['-2', '1.2', '10001', 'one', '0']) {
      change(bad);
      expect(input.getAttribute('aria-invalid')).toBe('true');
      expect(apply.disabled).toBe(true);
    }
    change('320');
    expect(apply.disabled).toBe(false);
    expect(panel.textContent).toContain('299 / 300');
    expect(patchConfig).not.toHaveBeenCalled();
    act(() => apply.click());
    expect(patchConfig).toHaveBeenCalledWith({ cableLengthsMm: { atx24: 320, eps8: 425 } });
    act(() => panel.querySelector<HTMLButtonElement>('button[type="button"]')!.click());
    expect(patchConfig).toHaveBeenLastCalledWith({ cableLengthsMm: {} });
    render(true);
    expect(panel.querySelector('form')).toBeNull();
    expect(panel.textContent).not.toContain('1/4');
  });
});
