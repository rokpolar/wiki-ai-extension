// @vitest-environment node
import { execFileSync } from 'node:child_process';
import { describe, expect, it } from 'vitest';
// @ts-expect-error -- plain .mjs ops script without type declarations
import * as contracts from '../../scripts/ops/check-api-contracts.mjs';

const python: string = contracts.resolvePython();
// Live parity needs an interpreter that can import the backend stack. A clean Node-only CI
// runner (build-studio-frontend) has system python3 without FastAPI, so skip there;
// build-studio-backend enforces live parity via `make studio-contracts`.
const backendPythonAvailable = (() => {
  try {
    execFileSync(python, ['-c', 'import fastapi, pydantic'], { stdio: 'ignore' });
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

  it('checks title resolution and the model detail fields the server sends', () => {
    expect(contracts.SCHEMA_MAP).toMatchObject({
      ResolvedProduct: 'ResolvedProduct', ResolvePartsResponse: 'ResolvePartsResponse',
    });
    const ifaces = contracts.parseInterfaces(sources);
    expect([...ifaces.get('ResolvedProduct').keys()]).toEqual(['id', 'kind', 'category', 'wikiTitle']);
    expect([...ifaces.get('ResolvePartsResponse').keys()]).toEqual(['resolved', 'unresolved']);
    expect(ifaces.get('ModelDetailResponse').has('renderJobId')).toBe(true);
    expect(keys).toContain('GET /api/studio/resolve-parts');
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

describe('domain client call-site guard', () => {
  it('current src/api domain clients have no unrecognized fetch calls', () => {
    expect(contracts.findUnrecognizedCalls(contracts.readApiSources())).toEqual([]);
  });

  it('flags fetchJson/fetch calls with a variable URL', () => {
    const problems: string[] = contracts.findUnrecognizedCalls([
      { file: 'buildsApi.ts', text: "const u = x;\nfetchJson<A<B>>(u);\nfetch(assetUrl('/api/ok'));\nfetch(url);" },
    ]);
    expect(problems).toHaveLength(2);
    expect(problems[0]).toMatch(/buildsApi\.ts:2/);
    expect(problems[1]).toMatch(/fetch\(\) call in buildsApi\.ts:4/);
  });

  it('flags globalThis.fetch / window.fetch with a variable URL', () => {
    const problems: string[] = contracts.findUnrecognizedCalls([
      { file: 'buildsApi.ts', text: 'globalThis.fetch(url);\nwindow.fetch(u);' },
    ]);
    expect(problems).toHaveLength(2);
  });

  it('validates fetchJson(assetUrl(...)) routes against OpenAPI', () => {
    const routes = contracts.extractRoutes([
      { file: 'buildsApi.ts', text: "fetchJson(assetUrl('/api/studio/missing'));" },
    ]);
    expect(routes.map((r: { path: string }) => r.path)).toContain('/api/studio/missing');
    const { errors } = contracts.checkRoutes(routes, { paths: {} }) as { errors: string[] };
    expect(errors.join('\n')).toMatch(/\/api\/studio\/missing/);
  });
  it('ignores prefetch() and extracts window.fetch with whitespace before the paren', () => {
    const routes = contracts.extractRoutes([
      { file: 'buildsApi.ts', text: "prefetch('/api/studio/example');\nwindow.fetch ('/api/studio/missing');" },
    ]);
    const paths = routes.map((r: { path: string }) => r.path);
    expect(paths).not.toContain('/api/studio/example');
    expect(paths).toContain('/api/studio/missing');
    const { errors } = contracts.checkRoutes(routes, { paths: {} }) as { errors: string[] };
    expect(errors.join('\n')).toMatch(/\/api\/studio\/missing/);
  });
});

describe.skipIf(!backendPythonAvailable)('OpenAPI SSOT parity (live backend export)', () => {
  it('every frontend route and key schema matches the backend OpenAPI', () => {
    const result = contracts.runContractCheck();
    expect(result.errors).toEqual([]);
    expect(result.ok).toBe(true);
    expect(result.routes.length).toBeGreaterThanOrEqual(15);
    expect(result.schemas.length).toBe(Object.keys(contracts.SCHEMA_MAP).length);
  }, 60_000);
});
