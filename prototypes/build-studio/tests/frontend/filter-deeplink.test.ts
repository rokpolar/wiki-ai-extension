import { describe, expect, it } from 'vitest';
import { cases as seedCases } from '../../backend/data/sffwiki_seed.json';
import { HARDWARE_CATALOG } from '../../src/engine/hardwareCatalog';
import {
  formatCategoryConflicts,
  parseStudioDeepLink,
  resolveStudioQuery,
  wikiArticleHref,
} from '../../src/utils/filterDeepLink';

const cases = seedCases.map((item) => ({
  id: item.id,
  name: item.name,
  wikiTitle: item.wikiTitle,
  wikiAliases: item.wikiAliases,
}));

describe('Build Studio deep links', () => {
  it('parses wiki, case, part, and filter query params', () => {
    const parsed = parseStudioDeepLink(
      '?case=dan-a4-h2o&wiki=Noctua%20NH-D12L&wikis=Corsair%20SF1000,FormD%20T1&part=sf1000&parts=rtx-5090-fe,sf1000&filter=sfx-air',
    );
    expect(parsed.caseId).toBe('dan-a4-h2o');
    expect(parsed.wikiTitles).toEqual(['Noctua NH-D12L', 'Corsair SF1000', 'FormD T1']);
    expect(parsed.partIds).toEqual(['sf1000', 'rtx-5090-fe']);
    expect(parsed.filterTemplate).toBe('sfx-air');
    expect(wikiArticleHref(null, 'DAN A4-H2O')).toBe('https://sffwiki.org/index.php/DAN_A4-H2O');
  });

  it('applies /api/studio/resolve-parts hits and falls back to the local catalog offline', async () => {
    const titled = HARDWARE_CATALOG.find((item) => item.wikiTitle && item.category === 'psu')!;
    const gpu = HARDWARE_CATALOG.find((item) => item.id === 'rtx-5090-fe')!;
    const viaApi = await resolveStudioQuery(
      '?wikis=Mystery%20Card,LAOPENG%20LP-P8&filter=itx-sandwich',
      HARDWARE_CATALOG,
      cases,
      async () => [
        { title: 'Mystery Card', id: gpu.id, kind: 'part', category: 'gpu' },
        { title: 'LAOPENG LP-P8', id: null, kind: null },
      ],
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
      async () => [
        { title: 'A', id: 'pa120-mini', kind: 'part', category: 'cooler' },
        { title: 'B', id: 'nh-l9a-am5', kind: 'part', category: 'cooler' },
      ],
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
    ['returns empty hits', async () => []],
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
