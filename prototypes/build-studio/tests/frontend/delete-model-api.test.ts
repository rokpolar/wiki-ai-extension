// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { deletePublishedModel } from '../../src/api/submissionsApi';

afterEach(() => vi.unstubAllGlobals());

it('deletes a published model with its slot and note', async () => {
  const reply = { partId: 'a b', removedSlots: ['radiator'], unlistedFromCatalog: true, previousRevisions: { radiator: 2 } };
  const request = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(reply), { status: 200 }));
  vi.stubGlobal('fetch', request);
  await expect(deletePublishedModel('a b', { slot: 'radiator', note: '중복 & 교체' })).resolves.toEqual(reply);
  await deletePublishedModel('x');
  const [first, second] = request.mock.calls;
  const url = new URL(first[0], 'https://sffwiki.org');
  expect(url.pathname).toMatch(/\/api\/studio\/models\/a%20b$/);
  expect(Object.fromEntries(url.searchParams)).toEqual({ slot: 'radiator', note: '중복 & 교체' });
  expect(first[1]?.method).toBe('DELETE');
  expect(second[0]).toMatch(/\/models\/x\?slot=all$/);
});
