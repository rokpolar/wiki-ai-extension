import { afterEach, describe, expect, it, vi } from 'vitest';
import { cases as seedCases } from '../../backend/data/sffwiki_seed.json';
import { resolvePartsByTitles, type ResolvedProduct } from '../../src/api/catalogApi';
import { HARDWARE_CATALOG } from '../../src/engine/domain/hardwareCatalog';
import {
  filterCompareHref,
  filterReturnHref,
  formatCategoryConflicts,
  parseStudioDeepLink,
  resolveStudioQuery,
} from '../../src/utils/filterDeepLink';

const cases = seedCases.map((item) => ({
  id: item.id,
  name: item.name,
  wikiTitle: item.wikiTitle,
  wikiAliases: item.wikiAliases,
}));

const product = (id: string, category: ResolvedProduct['category'], wikiTitle = id): ResolvedProduct =>
  ({ id, category, kind: category === 'case' ? 'case' : 'part', wikiTitle });

describe('Build Studio deep links', () => {
  it('parses wiki, case, part, and filter query params', () => {
    const parsed = parseStudioDeepLink(
      '?case=dan-a4-h2o&wiki=Noctua%20NH-D12L&wikis=Corsair%20SF1000,FormD%20T1&part=sf1000&parts=rtx-5090-fe,sf1000&filter=sfx-air',
    );
    expect(parsed.caseId).toBe('dan-a4-h2o');
    expect(parsed.wikiTitles).toEqual(['Noctua NH-D12L', 'Corsair SF1000', 'FormD T1']);
    expect(parsed.partIds).toEqual(['sf1000', 'rtx-5090-fe']);
    expect(parsed.filterTemplate).toBe('sfx-air');
  });

  it('applies /api/studio/resolve-parts hits and falls back to the local catalog offline', async () => {
    const titled = HARDWARE_CATALOG.find((item) => item.wikiTitle && item.category === 'psu')!;
    const gpu = HARDWARE_CATALOG.find((item) => item.id === 'rtx-5090-fe')!;
    const viaApi = await resolveStudioQuery(
      '?wikis=Mystery%20Card,LAOPENG%20LP-P8&filter=itx-sandwich',
      HARDWARE_CATALOG,
      cases,
      async () => ({ resolved: { 'Mystery Card': product(gpu.id, 'gpu') }, unresolved: ['LAOPENG LP-P8'] }),
    );
    expect(viaApi.selection.gpu).toBe(gpu.id);
    expect(viaApi.caseId).toBe('lp-p8');
    expect(viaApi.filterTemplate).toBe('itx-sandwich');

    const offline = await resolveStudioQuery(
      `?wiki=${encodeURIComponent(titled.wikiTitle!)}&wikis=${encodeURIComponent('FormD T1 V2.1')}&parts=${gpu.id},nh-l9a-am5`,
      HARDWARE_CATALOG,
      cases,
      async () => null,
    );
    expect(offline.caseId).toBe('formd-t1');
    expect(offline.selection.psu).toBe(titled.id);
    expect(offline.selection.gpu).toBe(gpu.id);
    expect(offline.selection.cooler).toBe('nh-l9a-am5');
    expect(offline.unresolvedTitles).toEqual([]);
  });

  it('reports same-category conflicts instead of silently overwriting', async () => {
    const result = await resolveStudioQuery(
      '?wikis=Noctua%20NF-A12x25%20PWM,Phanteks%20T30-120&parts=sf1000,seasonic-focus-gx-750',
      HARDWARE_CATALOG,
      cases,
      async () => null,
    );
    expect(result.selection.fan_top).toBe('phanteks-t30');
    expect(result.selection.psu).toBe('seasonic-focus-gx-750');
    expect(result.categoryConflicts).toEqual([
      expect.objectContaining({ category: 'fan_top', keptId: 'phanteks-t30', droppedId: 'nf-a12x25-brown' }),
      expect.objectContaining({ category: 'psu', keptId: 'seasonic-focus-gx-750', droppedId: 'sf1000' }),
    ]);
    const message = formatCategoryConflicts(result.categoryConflicts)!;
    expect(message).toContain('상단 팬');
    expect(message).toContain('파워 (PSU)');
  });

  it('does not flag repeated references to the same part or different categories', async () => {
    const result = await resolveStudioQuery(
      '?wiki=Corsair%20SF1000%20(2024)&parts=sf1000,rtx-5090-fe',
      HARDWARE_CATALOG,
      cases,
      async () => null,
    );
    expect(result.categoryConflicts).toEqual([]);
    expect(formatCategoryConflicts([])).toBeNull();
  });

  it('reports conflicts that come from API-resolved hits and the cooler param', async () => {
    const result = await resolveStudioQuery(
      '?wikis=A,B&cooler=nh-d12l',
      HARDWARE_CATALOG,
      cases,
      async () => ({
        resolved: { A: product('pa120-mini', 'cooler'), B: product('nh-l9a-am5', 'cooler') }, unresolved: [],
      }),
    );
    expect(result.selection.cooler).toBe('nh-d12l');
    expect(result.categoryConflicts.map((c) => [c.droppedId, c.keptId])).toEqual([
      ['pa120-mini', 'nh-l9a-am5'],
      ['nh-l9a-am5', 'nh-d12l'],
    ]);
  });

  it('lists unregistered titles and unknown part ids without breaking the rest', async () => {
    const result = await resolveStudioQuery(
      '?wikis=Totally%20Unknown%20Card,Corsair%20SF1000%20(2024)&parts=removed-dev-part,rtx-5090-fe',
      HARDWARE_CATALOG,
      cases,
      async () => null,
    );
    expect(result.unresolvedTitles).toEqual(['Totally Unknown Card']);
    expect(result.unresolvedPartIds).toEqual(['removed-dev-part']);
    expect(result.selection.psu).toBe('sf1000');
    expect(result.selection.gpu).toBe('rtx-5090-fe');
  });

  it('resolves colour aliases to the right SKU (black vs white)', async () => {
    const white = await resolveStudioQuery(
      '?wiki=Cooler%20Master%20MasterLiquid%20240%20Atmos%20White', HARDWARE_CATALOG, cases, async () => null);
    expect(white.selection.cooler).toBe('cm-atmos-240-white');
    const black = await resolveStudioQuery(
      '?wiki=MasterLiquid%20240%20Atmos%20Black', HARDWARE_CATALOG, cases, async () => null);
    expect(black.selection.cooler).toBe('cm-atmos-240');
    const ram = await resolveStudioQuery(
      '?wiki=TeamGroup%20T-CREATE%20EXPERT%20DDR5%20White', HARDWARE_CATALOG, cases, async () => null);
    expect(ram.selection.ram).toBe('tcreate-expert-white');
  });

  it.each([
    ['rejects', async () => { throw new Error('offline'); }],
    ['returns null', async () => null],
    ['resolves nothing', async () => ({ resolved: {}, unresolved: ['Seasonic FOCUS GX-850 (2024)', 'Mystery Part'] })],
  ])('falls back to the local catalog when the resolve API %s', async (_label, resolver) => {
    const result = await resolveStudioQuery(
      '?wikis=Seasonic%20FOCUS%20GX-850%20(2024),Mystery%20Part',
      HARDWARE_CATALOG,
      cases,
      resolver as () => Promise<null>,
    );
    expect(result.selection.psu).toBe('seasonic-focus-gx-850');
    expect(result.unresolvedTitles).toEqual(['Mystery Part']);
  });
});

describe('titles that contain commas', () => {
  it('keeps every wiki parameter whole and splits only the older wikis list', () => {
    const parsed = parseStudioDeepLink('?wiki=A%2CB&wiki=C&wikis=D,E%2CF&wikis=G&filter=GPU');
    expect(parsed.wikiTitles).toEqual(['A,B', 'C', 'D', 'E', 'F', 'G']);
    expect(parsed.filterTemplate).toBe('GPU');
    expect(parseStudioDeepLink('?wiki=%20&wikis=,,').wikiTitles).toEqual([]);
  });

  it('never gives an unresolved title in the middle a neighbour\'s product', async () => {
    const asked: string[][] = [];
    const result = await resolveStudioQuery(
      '?wiki=Card%2C%20Black&wiki=Missing%2C%20Thing&wiki=Power', HARDWARE_CATALOG, cases,
      async (titles) => {
        asked.push(titles);
        return {
          resolved: { Power: product('sf1000', 'psu'), 'Card, Black': product('rtx-5090-fe', 'gpu') },
          unresolved: ['Missing, Thing'],
        };
      },
    );
    expect(asked).toEqual([['Card, Black', 'Missing, Thing', 'Power']]);
    expect(result.selection).toMatchObject({ gpu: 'rtx-5090-fe', psu: 'sf1000' });
    expect(result.unresolvedTitles).toEqual(['Missing, Thing']);
    expect(result.categoryConflicts).toEqual([]);
  });

  it('looks up only the unanswered title locally, including products this session has not loaded', async () => {
    const result = await resolveStudioQuery(
      '?wiki=Mystery&wiki=Corsair%20SF1000%20(2024)&wiki=constructor&wiki=Newer', HARDWARE_CATALOG, cases,
      async () => ({
        resolved: { Mystery: product('rtx-5090-fe', 'gpu'), Newer: product('not-loaded', 'ram') },
        unresolved: ['Corsair SF1000 (2024)', 'constructor'],
      }),
    );
    expect(result.selection).toMatchObject({ gpu: 'rtx-5090-fe', psu: 'sf1000' });
    expect(result.unresolvedTitles).toEqual(['constructor', 'Newer']);
  });

  it('lets ?case=, ?part= and ?cooler= win over resolved titles', async () => {
    const result = await resolveStudioQuery(
      '?case=lp-p8&wiki=Chassis&wiki=Card&wiki=Air&part=rtx-5090-fe&cooler=nh-d12l', HARDWARE_CATALOG, cases,
      async () => ({
        resolved: {
          Chassis: product('formd-t1', 'case'), Card: product('rog-astral-5090', 'gpu'),
          Air: product('nh-l9a-am5', 'cooler'),
        },
        unresolved: [],
      }),
    );
    expect(result.caseId).toBe('lp-p8');
    expect(result.selection).toMatchObject({ gpu: 'rtx-5090-fe', cooler: 'nh-d12l' });
  });

  it('links back to the filter group with ?g=', () => {
    expect(filterCompareHref('GPU')).toBe('/filter-extension/?g=GPU');
    expect(filterReturnHref(' CPU 쿨러 & 팬 ')).toBe('/filter-extension/?g=CPU%20%EC%BF%A8%EB%9F%AC%20%26%20%ED%8C%AC');
    expect(filterCompareHref(' ')).toBe('/filter-extension/');
    expect(filterReturnHref(null)).toBeNull();
  });
});

describe('resolvePartsByTitles', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('repeats title once per product and returns the answer keyed by title', async () => {
    const answer = { resolved: { 'A,B': product('sf1000', 'psu') }, unresolved: ['C'] };
    const request = vi.fn(async (_url: string) => ({ ok: true, json: async () => answer }));
    vi.stubGlobal('window', globalThis);
    vi.stubGlobal('fetch', request);
    expect(await resolvePartsByTitles([' A,B ', 'C', 'C', ''])).toEqual(answer);
    expect(request.mock.calls[0][0]).toBe('/api/studio/resolve-parts?title=A%2CB&title=C');
    expect(await resolvePartsByTitles([' '])).toEqual({ resolved: {}, unresolved: [] });
    expect(request).toHaveBeenCalledOnce();
  });
});
