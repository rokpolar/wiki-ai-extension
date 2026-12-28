// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import App from '../../src/App';
import type { CaseCompareBar } from '../../src/components/CaseCompareBar';
import type { PartsSidebarProps } from '../../src/components/studio/PartsSidebar';
import { syncApprovedCases } from '../../src/engine/domain/caseRegistry';
import { setRuntimeCatalog } from '../../src/engine/domain/hardwareCatalog';
import type { BuildSelection } from '../../src/engine/domain/types';

/** Links opened before the live catalog has answered, through the real App. Only the engine and the panels are stubs. */
const seen = vi.hoisted(() => ({
  sidebar: null as unknown,
  compare: null as unknown,
  engine: { selection: null as unknown, caseId: '', slots: [] as { caseId: string; selection: unknown }[] },
}));
vi.mock('../../src/components/studio/PartsSidebar', () => ({
  PartsSidebar: (props: unknown) => { seen.sidebar = props; return null; },
}));
vi.mock('../../src/components/CaseCompareBar', () => ({
  CaseCompareBar: (props: unknown) => { seen.compare = props; return null; },
}));
vi.mock('../../src/engine/StudioEngine', () => ({
  StudioEngine: class {
    private callbacks: { onLoaded: () => void };
    constructor(_host: unknown, _config: unknown, callbacks: { onLoaded: () => void }) { this.callbacks = callbacks; }
    getGpuProfile() { return { recommendedQualityTier: 'high', pathtraceSupported: false }; }
    setBuildSelection(selection: unknown) { seen.engine.selection = selection; }
    setCatalog(_parts: unknown, selection?: unknown) { if (selection) seen.engine.selection = selection; }
    getCaseId() { return seen.engine.caseId; }
    async loadCaseById(id: string) { seen.engine.caseId = id; this.callbacks.onLoaded(); }
    syncComparison(slots: typeof seen.engine.slots) { seen.engine.slots = slots; }
    compareWarnings() { return []; }
    updateConfig() {}
    setAirflowConfig() {}
    setCameraAngle() {}
    setSpineSlotMode() {}
    refreshCaseAppearance() {}
    setCommunityCases() {}
    clearSandboxPreview() {}
    getSandboxProtectedTextures() { return new Set(); }
    dispose() {}
  },
}));

type Defaults = Partial<BuildSelection>;
const sidebar = () => seen.sidebar as PartsSidebarProps;
const compare = () => seen.compare as Parameters<typeof CaseCompareBar>[0];
const query = () => new URLSearchParams(window.location.search);

const community = {
  ...seed.cases.find((item) => item.id === 'fractal-design-terra')!, id: 'new-chassis', name: 'New Chassis', wikiTitle: 'New Chassis',
};
/** The live catalog after `sf1000` was unlisted: the server fills the gap in every case it serves. */
const liveCatalog = (defaults: Defaults = {}) => ({
  source: 'sffwiki+seed',
  cases: [...seed.cases, community].map((item) => ({
    ...item, defaultSelection: { ...item.defaultSelection, psu: 'loki-1000-sfxl', ...defaults },
  })),
  parts: seed.parts.filter((part) => part.id !== 'sf1000'),
});

let root: Root;
let host: HTMLElement;
let answer: (catalog: object | null) => Promise<void>;
const saved: Record<string, object> = {};

const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
async function open(search: string) {
  window.history.replaceState(null, '', '/' + search);
  await act(async () => root.render(<App />));
  await settle();
}
const pick = (category: Parameters<PartsSidebarProps['onPartChange']>[0], id: string) =>
  act(async () => sidebar().onPartChange(category, id));

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('innerWidth', 1440);
  const waiting: ((catalog: object | null) => void)[] = [];
  vi.stubGlobal('fetch', async (input: RequestInfo | URL) => {
    const url = String(input);
    const reply = (body: object | null) => new Response(JSON.stringify(body ?? {}), {
      status: body ? 200 : 503, headers: { 'Content-Type': 'application/json' },
    });
    const build = Object.keys(saved).find((id) => url.includes(`/builds/${id}`));
    if (build) return reply(saved[build]);
    if (!url.endsWith('/api/studio/catalog')) return reply(null);
    return reply(await new Promise<object | null>((resolve) => waiting.push(resolve)));
  });
  answer = async (catalog) => {
    expect(waiting.length).toBeGreaterThan(0);
    await act(async () => { for (const resolve of waiting.splice(0)) resolve(catalog); });
    await settle();
    await settle();
  };
  seen.sidebar = seen.compare = null;
  seen.engine = { selection: null, caseId: '', slots: [] };
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  window.history.replaceState(null, '', '/');
  syncApprovedCases([]);
  setRuntimeCatalog(null);
  vi.unstubAllGlobals();
});

it('replaces an unlisted default once the live catalog arrives', async () => {
  await open('?case=fractal-design-terra');
  expect(seen.engine.caseId).toBe('fractal-design-terra');
  const before = sidebar().selection;
  expect(before.psu).toBe('sf1000');
  await answer(liveCatalog());
  expect(sidebar().selection).toEqual({ ...before, psu: 'loki-1000-sfxl' });
  expect(seen.engine.selection).toEqual(sidebar().selection);
});

it('fills a slot the server leaves out, and empties one it clears', async () => {
  await open('?case=fractal-design-terra');
  await answer(liveCatalog({ psu: undefined, gpu: null }));
  const { psu, gpu } = sidebar().selection;
  expect(psu).not.toBe('sf1000');
  expect(seed.parts.find((part) => part.id === psu)?.category).toBe('psu');
  expect(gpu).toBeNull();
});

/** Terra revised to take Micro-ATX boards only, while the catalog has none: nothing fits on the server. */
const cleared = { mobo: null, ram: null, cooler: null };
const matxOnlyTerra = () => {
  const catalog = liveCatalog();
  return {
    ...catalog,
    cases: catalog.cases.map((item) => (item.id === 'fractal-design-terra'
      ? { ...item, defaultSelection: { ...item.defaultSelection, ...cleared } } : item)),
    parts: catalog.parts.filter((part) => part.id !== 'matx-b850m'),
  };
};

it('keeps slots empty that the server cleared for a revised case', async () => {
  await open('?case=fractal-design-terra');
  expect(sidebar().selection.mobo).toBe('rog-b850i');
  await answer(matxOnlyTerra());
  expect(sidebar().selection).toMatchObject({ ...cleared, gpu: 'rtx-5090-fe', psu: 'loki-1000-sfxl' });
  expect(seen.engine.selection).toEqual(sidebar().selection);
});

it('keeps them empty when the user switches to the case later', async () => {
  await open('?case=formd-t1');
  await answer(matxOnlyTerra());
  await act(async () => sidebar().onCaseSwitch('fractal-design-terra'));
  expect(sidebar().selection).toMatchObject(cleared);
});

it('keeps them empty in comparison slots that are added or changed', async () => {
  await open('?compare=formd-t1,dan-a4-h2o');
  await answer(matxOnlyTerra());
  await act(async () => compare().addCase('fractal-design-terra'));
  await act(async () => compare().changeCase(1, 'fractal-design-terra'));
  expect(compare().slots.map(({ caseId }) => caseId)).toEqual(['formd-t1', 'fractal-design-terra', 'fractal-design-terra']);
  for (const { selection } of compare().slots.slice(1)) expect(selection).toMatchObject(cleared);
});

it('keeps every slot the user changed, also an emptied one, and moves the others', async () => {
  await open('?case=fractal-design-terra');
  await pick('psu', '');
  await pick('gpu', 'rtx-4000-sff-ada');
  await answer(liveCatalog({ cooler: 'axp90-x47-cu', gpu: 'proart-4080s' }));
  expect(sidebar().selection).toMatchObject({ psu: null, gpu: 'rtx-4000-sff-ada', cooler: 'axp90-x47-cu' });
  expect(seen.engine.selection).toEqual(sidebar().selection);
});

it('leaves the build alone when the catalog is refreshed later', async () => {
  await open('?case=fractal-design-terra');
  await answer(liveCatalog());
  const before = sidebar().selection;
  await act(async () => sidebar().onCatalogOpen!());
  await answer(liveCatalog({ cooler: 'axp90-x47-cu', gpu: 'proart-4080s' }));
  expect(sidebar().selection).toEqual(before);
});

it('reconciles after a refresh when the first request failed', async () => {
  await open('?case=fractal-design-terra');
  await answer(null);
  expect(sidebar().selection.psu).toBe('sf1000');
  await act(async () => sidebar().onCatalogOpen!());
  await answer(liveCatalog());
  expect(sidebar().selection.psu).toBe('loki-1000-sfxl');
});

it('covers a case the user switched to before the catalog arrived', async () => {
  await open('?case=fractal-design-terra');
  await act(async () => sidebar().onCaseSwitch('formd-t1'));
  expect(sidebar().selection.psu).toBe('sf1000');
  await answer(liveCatalog());
  expect(sidebar().config.caseId).toBe('formd-t1');
  expect(sidebar().selection.psu).toBe('loki-1000-sfxl');
});

it('keeps the parts a link names', async () => {
  await open('?case=fractal-design-terra&part=proart-4080s');
  await answer(liveCatalog({ gpu: 'rtx-4000-sff-ada' }));
  expect(sidebar().selection).toMatchObject({ gpu: 'proart-4080s', psu: 'loki-1000-sfxl' });
});

it('restores a saved build as it was saved', async () => {
  const selection = { ...seed.cases.find((item) => item.id === 'fractal-design-terra')!.defaultSelection, psu: null, cooler: 'nh-l9a-am5' };
  saved.b1 = { id: 'b1', payload: {
    schemaVersion: 1, title: 'Saved', caseId: 'fractal-design-terra', selection, partFinishes: {}, studioConfig: {},
  } };
  await open('?build=b1');
  await answer(liveCatalog({ cooler: 'axp90-x47-cu' }));
  expect(sidebar().selection).toEqual(selection);
  await act(async () => sidebar().onCatalogOpen!());
  await answer(liveCatalog({ cooler: 'axp90-x53-black' }));
  expect(sidebar().selection).toEqual(selection);
});

describe('a shared build that leaves slots out', () => {
  const share = (selection: Defaults) => {
    saved.partial = { id: 'partial', payload: {
      schemaVersion: 1, title: 'Partial', caseId: 'fractal-design-terra', selection, partFinishes: {}, studioConfig: {},
    } };
    return open('?build=partial');
  };

  it('gets the defaults the server serves for them, not the bundled ones', async () => {
    await share({ gpu: null });
    await answer(matxOnlyTerra());
    expect(sidebar().selection).toMatchObject({ ...cleared, gpu: null, psu: 'loki-1000-sfxl' });
    expect(seen.engine.selection).toEqual(sidebar().selection);
  });

  it('moves only those once a catalog arrives that was not there yet', async () => {
    await share({ gpu: null, cooler: 'nh-l9a-am5' });
    await answer(null);
    expect(sidebar().selection).toMatchObject({ mobo: 'rog-b850i', gpu: null, cooler: 'nh-l9a-am5' });
    await act(async () => sidebar().onCatalogOpen!());
    await answer(matxOnlyTerra());
    expect(sidebar().selection).toMatchObject({
      mobo: null, ram: null, gpu: null, cooler: 'nh-l9a-am5', psu: 'loki-1000-sfxl',
    });
    expect(seen.engine.selection).toEqual(sidebar().selection);
  });

  it('keeps what it states, whatever the server serves', async () => {
    await share({ mobo: 'rog-b850i', gpu: null });
    await answer(matxOnlyTerra());
    expect(sidebar().selection).toMatchObject({ mobo: 'rog-b850i', ram: null, cooler: null, gpu: null });
  });
});

const psus = () => compare().slots.map(({ selection }) => selection.psu);

it('reconciles every slot of a comparison that was opened from the bundled catalog', async () => {
  await open('?compare=fractal-design-terra,formd-t1,dan-a4-h2o');
  expect(psus()).toEqual(['sf1000', 'sf1000', 'sf1000']);
  await act(async () => compare().focus(1));
  await pick('psu', '');
  await act(async () => compare().focus(0));
  await answer(liveCatalog());
  expect(psus()).toEqual(['loki-1000-sfxl', null, 'loki-1000-sfxl']);
  expect(seen.engine.slots.map(({ selection }) => (selection as BuildSelection).psu)).toEqual(psus());
});

it('follows slots that are removed or duplicated before the catalog arrives', async () => {
  await open('?compare=fractal-design-terra,formd-t1,dan-a4-h2o');
  await act(async () => compare().focus(1));
  await pick('psu', '');
  await act(async () => compare().duplicate());
  await act(async () => compare().remove(0));
  expect(compare().slots.map(({ caseId }) => caseId)).toEqual(['formd-t1', 'dan-a4-h2o', 'formd-t1']);
  await answer(liveCatalog());
  expect(psus()).toEqual([null, 'loki-1000-sfxl', null]);
});

it('keeps tracking the build that stays when the comparison is closed', async () => {
  await open('?compare=fractal-design-terra,formd-t1');
  await act(async () => compare().focus(1));
  await pick('cooler', 'nh-l9a-am5');
  await act(async () => compare().close());
  await answer(liveCatalog({ cooler: 'axp90-x47-cu' }));
  expect(sidebar().selection).toMatchObject({ psu: 'loki-1000-sfxl', cooler: 'nh-l9a-am5' });
  // The main engine showed the first slot until now; it has to follow the build that stayed.
  expect(seen.engine.caseId).toBe('formd-t1');
  expect(seen.engine.selection).toEqual(sidebar().selection);
  expect(query().get('compare')).toBeNull();
  expect(query().get('case')).toBe('formd-t1');
});

it('opens the case that still exists when the other compared case was deleted', async () => {
  await open('?compare=deleted-case,formd-t1');
  await answer(liveCatalog());
  expect(seen.compare).toBeNull();
  expect(seen.engine.caseId).toBe('formd-t1');
  expect(query().get('compare')).toBeNull();
  expect(query().get('case')).toBe('formd-t1');
});

it.each([
  ['new-chassis,fractal-design-terra'],
  ['fractal-design-terra,new-chassis'],
  ['formd-t1,new-chassis,fractal-design-terra'],
])('waits with ?compare=%s until the community case is known', async (ids) => {
  await open('?compare=' + ids);
  expect(query().get('compare')).toBe(ids);
  expect(seen.compare).toBeNull();
  await answer(liveCatalog());
  expect(compare().slots.map(({ caseId }) => caseId).join(',')).toBe(ids);
  expect(psus().every((psu) => psu === 'loki-1000-sfxl')).toBe(true);
  expect(query().get('compare')).toBe(ids);
  expect(seen.engine.slots.map(({ caseId }) => caseId).join(',')).toBe(ids);
  expect(seen.engine.caseId).toBe(ids.split(',')[0]);
});

it('gives the first slot of a waiting comparison the parts its link names', async () => {
  await open('?compare=new-chassis,fractal-design-terra&part=proart-4080s');
  await answer(liveCatalog());
  expect(compare().slots.map(({ selection }) => selection.gpu)).toEqual(['proart-4080s', 'rtx-5090-fe']);
});

it('drops an ID that the live registry does not know either', async () => {
  await open('?compare=gone-case,formd-t1,new-chassis');
  await answer(liveCatalog());
  expect(compare().slots.map(({ caseId }) => caseId)).toEqual(['formd-t1', 'new-chassis']);
  expect(query().get('compare')).toBe('formd-t1,new-chassis');
  expect(seen.engine.caseId).toBe('formd-t1');
});

it('keeps the link when the catalog cannot be loaded and completes it after a refresh', async () => {
  const ids = 'fractal-design-terra,new-chassis,formd-t1';
  await open('?compare=' + ids);
  await answer(null);
  expect(compare().slots.map(({ caseId }) => caseId)).toEqual(['fractal-design-terra', 'formd-t1']);
  expect(query().get('compare')).toBe(ids);
  await act(async () => sidebar().onCatalogOpen!());
  await answer(liveCatalog());
  expect(compare().slots.map(({ caseId }) => caseId).join(',')).toBe(ids);
  expect(query().get('compare')).toBe(ids);
});
