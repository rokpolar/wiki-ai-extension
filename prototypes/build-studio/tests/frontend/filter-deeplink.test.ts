import { describe, expect, it } from 'vitest';
import { cases as seedCases } from '../../backend/data/sffwiki_seed.json';
import { HARDWARE_CATALOG } from '../../src/engine/hardwareCatalog';
import {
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
});
