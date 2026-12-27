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
import { parseInitialStateFromUrl, sanitizeRestoredStudioConfig } from '../../src/utils/studioConfig';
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
    ['', ['essential', true, 'carbon-black']],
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
  });
});
