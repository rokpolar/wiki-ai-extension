import { describe, expect, it } from 'vitest';
import { validateGlbBuffer } from '../../src/engine/domain/glbValidator';
import {
  UNIVERSAL_FAN_COOLER_FINISHES, getDefaultPartFinishId, getPartFinishes, isNativePartFinish, resolvePartFinish,
  sanitizePartFinishes,
} from '../../src/engine/domain/partFinishes';
import type { CaseFinishSpec, HardwareCatalogItem, MountOptions, PartCategory } from '../../src/engine/domain/types';
import {
  parseInitialStateFromUrl, parsePartFinishesParam, sanitizeMountOptions, sanitizeRestoredStudioConfig,
  serializePartFinishesParam, syncMountOptionsParam,
} from '../../src/utils/studioConfig';
import { moveFanBetweenSockets } from '../../src/engine/assembly/fanSlotLayout';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import { makeGlb } from './glb-fixture';

const part = (category: PartCategory, over: Partial<HardwareCatalogItem> = {}): HardwareCatalogItem => ({
  id: 'part', category, name: 'Part', brand: 'Brand', subtitle: '', socketId: 'socket', specs: {}, ...over,
});
const finish = (id: string): CaseFinishSpec => ({
  id, label: id, swatchHex: '#111111', albedoHex: '#111111', secondaryHex: '#222222', railHex: '#333333',
  metalness: 0.2, roughness: 0.5,
});
const own = [finish('black'), finish('white')];

describe('finish lookup', () => {
  it('offers the universal colors on fans and coolers only', () => {
    for (const category of ['cooler', 'fan_top', 'fan_rear'] as const) {
      expect(getPartFinishes(part(category))).toBe(UNIVERSAL_FAN_COOLER_FINISHES);
      expect(getPartFinishes(part(category, { finishes: own }))).toBe(own);
    }
    expect(getPartFinishes(part('gpu'))).toEqual([]);
    expect(getPartFinishes(part('gpu', { finishes: [own[0]] }))).toEqual([]);
    expect(getPartFinishes(part('gpu', { finishes: own }))).toBe(own);
    expect(getPartFinishes(null)).toEqual([]);
  });

  it('leaves out the universal color a single-finish part already ships with', () => {
    const fan = part('fan_top', { finishes: [finish('matte-black')], defaultFinish: null });
    expect(getPartFinishes(fan).map((f) => f.id)).toEqual(['default', 'arctic-white', 'anodized-silver']);
    expect(getDefaultPartFinishId(fan)).toBe('matte-black');
    expect(getPartFinishes(part('fan_top', { finishes: [finish('teal')] }))).toHaveLength(4);
  });

  it('picks the declared default, then the first finish', () => {
    expect(getDefaultPartFinishId(part('gpu', { finishes: own, defaultFinish: 'white' }))).toBe('white');
    expect(getDefaultPartFinishId(part('gpu', { finishes: own }))).toBe('black');
    expect(getDefaultPartFinishId(null)).toBe('default');
  });

  it('keeps native materials for the default finish', () => {
    const gpu = part('gpu', { finishes: own });
    for (const id of [undefined, 'default', 'black']) {
      expect(isNativePartFinish(gpu, id)).toBe(true);
      expect(resolvePartFinish(gpu, id)).toBeNull();
    }
    const whiteByDefault = part('gpu', { finishes: own, defaultFinish: 'white' });
    expect(resolvePartFinish(whiteByDefault, 'white')).toBeNull();
    expect(resolvePartFinish(whiteByDefault, 'black')).toBe(own[0]);
  });

  it('resolves alternates, universal colors and the legacy copper finish', () => {
    expect(resolvePartFinish(part('gpu', { finishes: own }), 'white')).toBe(own[1]);
    expect(resolvePartFinish(part('fan_top'), 'matte-black')).toMatchObject({ albedoHex: '#20242b', roughness: 0.56 });
    expect(resolvePartFinish(part('cooler'), 'copper-edition')).toMatchObject({ id: 'copper-edition', metalness: 0.88 });
    expect(resolvePartFinish(part('cooler'), 'no-such-finish')).toBeNull();
  });
});

describe('moving a fan', () => {
  it('keeps an inherited color unless the socket has its own', () => {
    const move = (fanSlots: MountOptions['fanSlots']) => moveFanBetweenSockets(
      { ...DEFAULT_STUDIO_CONFIG.mountOptions, fanSlots }, 'socket_fan_top_1', 'socket_fan_front_1', 'fan', 'intake', 'white',
    ).fanSlots!.socket_fan_front_1.finishId;
    expect(move(undefined)).toBe('white');
    expect(move({ socket_fan_top_1: { finishId: 'black' } })).toBe('black');
  });

  it('takes its color along and leaves none on the vacated socket', () => {
    const options = {
      ...DEFAULT_STUDIO_CONFIG.mountOptions,
      fanSlots: {
        socket_fan_top_1: { partId: 'fan', finishId: 'white' }, socket_fan_front_1: { finishId: 'black' },
      },
    };
    expect(moveFanBetweenSockets(options, 'socket_fan_top_1', 'socket_fan_front_1', 'fan', 'intake').fanSlots).toEqual({
      socket_fan_top_1: { partId: null },
      socket_fan_front_1: { partId: 'fan', direction: 'intake', railOffsetMm: 0, finishId: 'white' },
    });
  });
});

describe('?mountOptions=', () => {
  const defaults = DEFAULT_STUDIO_CONFIG.mountOptions;
  const link = (query = '') => new URL(`https://studio.test/${query}`);

  it('replaces a stale value with only what differs from the defaults, and survives a reload', () => {
    const url = link('?mountOptions={"psuFlip":true}');
    const edited = { ...defaults, fanSlots: { socket_fan_front_1: { finishId: 'arctic-white' } } };
    syncMountOptionsParam(url, edited);
    expect(JSON.parse(url.searchParams.get('mountOptions')!)).toEqual({ fanSlots: edited.fanSlots });
    expect(parseInitialStateFromUrl(url.search, () => false).config.mountOptions).toEqual(edited);
  });

  it('is dropped for the defaults and leaves a saved build link alone', () => {
    const url = link('?mountOptions={"psuFlip":true}');
    syncMountOptionsParam(url, { ...defaults, fanSlots: {} });
    expect(url.searchParams.has('mountOptions')).toBe(false);
    const build = link('?build=abc');
    syncMountOptionsParam(build, { ...defaults, psuFlip: true });
    expect(build.search).toBe('?build=abc');
  });
});

describe('sanitizing', () => {
  it('drops unknown categories, prototype keys and malformed ids', () => {
    const raw = JSON.parse('{"cooler":"white","case":"white","gpu":"Bad Id","ram":3,"__proto__":{"psu":"white"}}');
    expect(sanitizePartFinishes(raw)).toEqual({ cooler: 'white' });
    expect(sanitizePartFinishes(Object.create({ psu: 'white' }))).toEqual({});
    for (const junk of [null, 'x', ['white']]) expect(sanitizePartFinishes(junk)).toEqual({});
  });

  it('accepts a valid finishId on a fan slot', () => {
    const { fanSlots } = sanitizeMountOptions({
      fanSlots: {
        socket_fan_top_1: { finishId: 'matte-black' },
        socket_fan_top_2: { finishId: '<script>', direction: 'intake' },
        socket_fan_top_3: { finishId: 'a'.repeat(49) },
      },
    });
    expect(fanSlots).toEqual({
      socket_fan_top_1: { finishId: 'matte-black' }, socket_fan_top_2: { direction: 'intake' },
    });
  });

  it('sanitizes partFinishes of a restored config only when present', () => {
    expect(sanitizeRestoredStudioConfig({ partFinishes: { cooler: 'white', nope: 'white' } }, 'lp-p8').partFinishes)
      .toEqual({ cooler: 'white' });
    expect(sanitizeRestoredStudioConfig({}, 'lp-p8')).not.toHaveProperty('partFinishes');
  });
});

describe('?pfin=', () => {
  it('round-trips through the URL and omits defaults', () => {
    const value = serializePartFinishesParam({ cooler: 'white', fan_top: 'matte-black', fan_rear: 'default' });
    expect(value).toBe('cooler:white,fan_top:matte-black');
    const expected = { cooler: 'white', fan_top: 'matte-black' };
    expect(parsePartFinishesParam(value)).toEqual(expected);
    const search = `?${new URLSearchParams({ pfin: value! })}`;
    expect(parseInitialStateFromUrl(search, () => false).config.partFinishes).toEqual(expected);
  });

  it('serializes nothing for defaults and ignores malformed pairs', () => {
    expect(serializePartFinishesParam({ cooler: 'default' })).toBeNull();
    expect(serializePartFinishesParam(undefined)).toBeNull();
    expect(parsePartFinishesParam(null)).toEqual({});
    expect(parsePartFinishesParam('cooler,gpu:a:b,__proto__:white,case:white,ram:,fan_top:default,psu:white'))
      .toEqual({ psu: 'white' });
  });
});

describe.each([['fan_top', 'fan.120.v1'], ['cooler', 'cooler.cpu.v1']] as const)('%s GLB finishes', (category, mountInterface) => {
  const finishesCheck = async (extras: Record<string, unknown>) => {
    const nodes = [{ name: 'mate_primary', extras: { role: 'mate', mountInterface, assetSpecVersion: '2.0', ...extras } }];
    const report = await validateGlbBuffer(makeGlb({ nodes }), 'test.glb', category);
    report.dispose();
    return report.checks.find((c) => c.id === 'finishes');
  };

  it('validates mate_primary finishes and fixedParts', async () => {
    const finishes = [{ label: 'Black', albedoHex: '#111111' }, { label: 'White', albedoHex: '#eeeeee' }];
    expect(await finishesCheck({ finishes })).toMatchObject({ severity: 'pass', detail: '2종 (Black, White)' });
    expect(await finishesCheck({ finishes: [{ label: 'Black', albedoHex: 'red' }] })).toMatchObject({ severity: 'fail' });
    expect(await finishesCheck({ fixedParts: [{ role: '', hex: '#111111' }] })).toMatchObject({ severity: 'fail' });
    expect(await finishesCheck({})).toBeUndefined();
  });
});
