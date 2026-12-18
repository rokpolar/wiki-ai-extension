// @vitest-environment node
import { execFileSync } from 'node:child_process';
import { describe, expect, it } from 'vitest';
// @ts-expect-error -- plain .mjs ops script without type declarations
import * as contracts from '../../scripts/ops/check-api-contracts.mjs';

const python: string = contracts.resolvePython();
const pythonAvailable = (() => {
  try {
    execFileSync(python, ['--version'], { stdio: 'ignore' });
    return true;
  } catch {
    return false;
  }
})();

describe('src/api route extraction', () => {
  const sources = contracts.readApiSources();
  const routes: Array<{ method: string; path: string }> = contracts.extractRoutes(sources);
  const keys = routes.map((r) => `${r.method.toUpperCase()} ${r.path}`);

  it('finds the core Studio endpoints with methods and templated params', () => {
    for (const key of [
      'GET /api/studio/catalog',
      'POST /api/studio/compatibility',
      'POST /api/studio/builds',
      'GET /api/studio/builds',
      'GET /api/studio/builds/{}',
      'POST /api/studio/builds/{}/like',
      'GET /api/studio/me',
      'GET /api/studio/wiki/search',
      'POST /api/studio/submissions',
      'POST /api/studio/submissions/{}/approve',
      'POST /api/studio/submissions/{}/reject',
      'POST /api/studio/convert',
    ]) {
      expect(keys).toContain(key);
    }
  });

  it('parses interface fields including extends', () => {
    const ifaces = contracts.parseInterfaces(sources);
    expect([...ifaces.get('WikiSearchItem').keys()]).toEqual(
      expect.arrayContaining(['wikiTitle', 'source', 'hasExistingModel', 'kind', 'brand'])
    );
  });

  it('flags drift against a synthetic schema', () => {
    const fake = {
      paths: { '/api/studio/catalog': { post: {} } },
      components: { schemas: { CatalogResponse: { properties: { source: {}, cases: {} }, required: ['source', 'renamed'] } } },
    };
    const routeRes = contracts.checkRoutes([{ method: 'get', path: '/api/studio/catalog', file: 'x.ts' }], fake);
    expect(routeRes.errors[0]).toMatch(/method missing/);
    const schemaRes = contracts.checkSchemas(contracts.parseInterfaces(sources), fake, {
      RemoteCatalogResponse: 'CatalogResponse',
    });
    expect(schemaRes.errors.join('\n')).toMatch(/parts/);
    expect(schemaRes.errors.join('\n')).toMatch(/renamed/);
  });
});

describe.skipIf(!pythonAvailable)('OpenAPI SSOT parity (live backend export)', () => {
  it('every frontend route and key schema matches the backend OpenAPI', () => {
    const result = contracts.runContractCheck();
    expect(result.errors).toEqual([]);
    expect(result.ok).toBe(true);
    expect(result.routes.length).toBeGreaterThanOrEqual(15);
    expect(result.schemas.length).toBe(Object.keys(contracts.SCHEMA_MAP).length);
  }, 60_000);
});
