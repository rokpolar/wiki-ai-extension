import { afterEach, expect, it } from 'vitest';
import { HARDWARE_CATALOG, getCatalogItem, setRuntimeCatalog } from '../../src/engine/domain/hardwareCatalog';
import type { HardwareCatalogItem, PartCategory } from '../../src/engine/domain/types';
import { resolveStudioQuery } from '../../src/utils/filterDeepLink';
import { mountBuild } from './datum-scene';

afterEach(() => setRuntimeCatalog(null));

it('mounts parts with newly approved IDs and resolves AIO links using the live catalog', async () => {
  const items: HardwareCatalogItem[] = [];
  function add(id: string, category: PartCategory, key: string = category) {
    const model = HARDWARE_CATALOG.find(p => p.id === id)!;
    const item = { ...model, id: 'community-' + key, category, name: 'Community ' + key };
    items.push(item);
    return item.id;
  }
  const selection = {
    mobo: add('rog-b850i', 'mobo'), ram: add('trident-z5-rgb', 'ram'),
    gpu: add('rtx-5090-fe', 'gpu'), psu: add('sf1000', 'psu'),
    cooler: add('pa120-mini', 'cooler'), fan_top: add('nf-a12x25-brown', 'fan_top'),
    fan_rear: add('nf-a12x25-brown', 'fan_rear'),
  };
  const aio = add('cm-atmos-240', 'cooler', 'aio');
  setRuntimeCatalog(items);
  const id = 'mcprue-apollo-s-v5';
  const build = await mountBuild(id, selection);
  expect(build.unmounted).toEqual([]);
  expect([...build.byCategory.keys()].sort()).toEqual(Object.keys(selection).sort());
  const link = await resolveStudioQuery('?case=' + id + '&cooler=' + aio, items, []);
  expect(link.selection.cooler).toBe(aio);
  expect(getCatalogItem(aio)?.coolerStyle).toBe('aio');
  const water = await mountBuild(id, { mobo: selection.mobo, cooler: aio });
  expect(water.unmounted).toEqual([]);
  expect(water.mounted.has('socket_cooler_cpu')).toBe(true);
});
