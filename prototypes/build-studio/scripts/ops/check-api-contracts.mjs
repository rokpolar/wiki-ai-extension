#!/usr/bin/env node
/**
 * OpenAPI SSOT <-> frontend `src/api/*.ts` contract parity check.
 *
 * - Exports the live OpenAPI schema from the FastAPI backend (no committed snapshot).
 * - Every route + HTTP method called from src/api/*.ts must exist in OpenAPI `paths`.
 * - Key TS interfaces must match their OpenAPI component schema fields:
 *     * every TS field must exist in the schema (catches renames / typos)
 *     * every schema-required field must be declared in TS (catches missing fields)
 *   Optional schema fields the frontend ignores are reported as info only.
 *
 * Exit 0 on parity, 1 with exact diffs on drift.
 */
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
export const STUDIO_ROOT = resolve(HERE, '../..');
export const BACKEND_DIR = join(STUDIO_ROOT, 'backend');
export const API_DIR = join(STUDIO_ROOT, 'src/api');

/** TS interface name -> OpenAPI component schema name. */
export const SCHEMA_MAP = {
  RemoteCatalogResponse: 'CatalogResponse',
  SavedBuildPayload: 'SavedBuildPayload',
  SavedBuildRecord: 'SavedBuildRecord',
  SavedBuildSummary: 'SavedBuildSummary',
  BuildListResponse: 'BuildListResponse',
  BuildLikeResponse: 'BuildLikeResponse',
  AssetLookupResponse: 'AssetLookupResponse',
  ResolvedProduct: 'ResolvedProduct',
  ResolvePartsResponse: 'ResolvePartsResponse',
  RemoteCompatibilityResponse: 'CompatibilityResponse',
  WikiPageVerification: 'WikiPageVerification',
  WikiSearchItem: 'WikiSearchItem',
  WikiSearchResponse: 'WikiSearchResponse',
  WikiModelAuditResponse: 'WikiModelAuditResponse',
  ModelSubmission: 'ModelSubmission',
  SubmissionListResponse: 'SubmissionListResponse',
  SubmissionDiscardResponse: 'SubmissionDiscardResponse',
  GlbValidateResponse: 'GlbValidateResponse',
  ModelDetailResponse: 'ModelDetailResponse',
  ModelRevision: 'ModelRevision',
  ModelRevisionListResponse: 'ModelRevisionListResponse',
  ModelRollbackRequest: 'ModelRollbackRequest',
  ModelRollbackResponse: 'ModelRollbackResponse',
  ModelDeleteResponse: 'ModelDeleteResponse',
  ModelFinishesUpdateRequest: 'ModelFinishesUpdateRequest',
  ModelFinishesResponse: 'ModelFinishesResponse',
  ApiTokenSummary: 'ApiTokenSummary',
  ApiTokenCreateRequest: 'ApiTokenCreateRequest',
  ApiTokenCreateResponse: 'ApiTokenCreateResponse',
  ApiTokenListResponse: 'ApiTokenListResponse',
  ApiTokenRevokeResponse: 'ApiTokenRevokeResponse',
};

/** Domain types nested in the API payloads. They live in the engine's `types.ts`, not in src/api. */
export const DOMAIN_TYPES_FILE = join(STUDIO_ROOT, 'src/engine/domain/types.ts');
export const DOMAIN_SCHEMA_MAP = {
  CaseFinishSpec: 'CaseFinishSpec',
  CaseFixedPartSpec: 'CaseFixedPartSpec',
  LedProfileSpec: 'LedProfileSpec',
};

export function resolvePython() {
  if (process.env.PYTHON) return process.env.PYTHON;
  const venv = resolve(STUDIO_ROOT, '../../.venv/bin/python');
  return existsSync(venv) ? venv : 'python3';
}

export function exportOpenApi(python = resolvePython()) {
  const out = execFileSync(python, ['-m', 'app.api.export_openapi'], {
    cwd: BACKEND_DIR,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
    maxBuffer: 64 * 1024 * 1024,
  });
  return JSON.parse(out);
}

export function readApiSources(dir = API_DIR) {
  return readdirSync(dir)
    .filter((f) => f.endsWith('.ts') && !f.endsWith('.d.ts'))
    .sort()
    .map((file) => ({ file, text: readFileSync(join(dir, file), 'utf8') }));
}

/** Normalize a URL literal: strip query, turn `${...}` segments into `{}`. */
function normalizeUrl(raw) {
  let url = raw.replace(/(?<=\/)\$\{[^}]*\}(?=\/|$|\$\{|\?)/g, '{}');
  url = url.replace(/\$\{.*$/, ''); // trailing query interpolation like ${qs} / ${qs ? `?${qs}` : ''}
  url = url.split('?')[0];
  return url.replace(/\/+$/, '');
}

/**
 * Extract `{ method, path, file }` for every `fetchJson(...)` / `fetch(assetUrl(...))` call.
 * Dynamic final segments that iterate a literal union (e.g. `${action}` with
 * `'approve' | 'reject'`) are expanded.
 */
export function extractRoutes(sources) {
  const routes = [];
  const callRe = /(?<![\w$.])(?:(?:globalThis|window)\.)?(?:fetchJson<[^>(]*(?:<[^>]*>[^>(]*)*>|fetchJson|fetch)\s*\(\s*(?:assetUrl\(\s*)?(['`])(\/api\/[^'`]*)\1/g;
  for (const { file, text } of sources) {
    for (const m of text.matchAll(callRe)) {
      const rawUrl = m[2];
      // Look at the call args (until the closing of the statement) for the method.
      const tail = text.slice(m.index, m.index + 400);
      const end = tail.search(/\);\s*(\n|$)|\n\s*\}\s*\n/);
      const window = end > 0 ? tail.slice(0, end) : tail;
      const methodMatch = window.match(/method:\s*'([A-Z]+)'/);
      const method = (methodMatch?.[1] ?? 'GET').toLowerCase();

      // Expand `${action}` style literal-union segments.
      const unionSeg = rawUrl.match(/\/\$\{(\w+)\}$/);
      let expansions = null;
      if (unionSeg) {
        const decl = text.match(new RegExp(`\\b${unionSeg[1]}\\s*:\\s*((?:'[^']+'\\s*\\|?\\s*)+)`));
        if (decl) expansions = [...decl[1].matchAll(/'([^']+)'/g)].map((x) => x[1]);
      }
      const urls = expansions
        ? expansions.map((v) => rawUrl.replace(/\$\{\w+\}$/, v))
        : [rawUrl];
      for (const u of urls) routes.push({ method, path: normalizeUrl(u), file, raw: rawUrl });
    }
  }
  return routes;
}

/** Domain client files whose every fetch call must use a statically checkable route. */
export const DOMAIN_CLIENT_FILES = ['catalogApi.ts', 'buildsApi.ts', 'submissionsApi.ts'];

const RECOGNIZED_FIRST_ARG = /^(?:(['`])\/api\/|assetUrl\(\s*(['`])\/api\/)/;

/**
 * Find `fetchJson(...)` / `fetchJson<T>(...)` / `fetch(...)` calls in domain client files
 * whose first argument is not a literal/template `/api/...` route (or `assetUrl('/api/...')`).
 * Such calls would otherwise be silently skipped by `extractRoutes`.
 */
export function findUnrecognizedCalls(sources, files = DOMAIN_CLIENT_FILES) {
  const problems = [];
  for (const { file, text } of sources) {
    if (!files.includes(file)) continue;
    for (const m of text.matchAll(/(?<![\w$.])((?:globalThis\.|window\.)?fetch|fetchJson)\s*(?=[<(])/g)) {
      let i = m.index + m[0].length;
      if (text[i] === '<') {
        let depth = 0;
        for (; i < text.length; i++) {
          if (text[i] === '<') depth++;
          else if (text[i] === '>' && text[i - 1] !== '=' && --depth === 0) { i++; break; }
        }
        while (/\s/.test(text[i] ?? '')) i++;
        if (text[i] !== '(') continue; // not a call (e.g. a type expression)
      }
      const before = text.slice(Math.max(0, m.index - 20), m.index);
      if (/function\s+$/.test(before)) continue; // local definition, not a call
      const arg = text.slice(i + 1).trimStart();
      if (RECOGNIZED_FIRST_ARG.test(arg)) continue;
      const line = text.slice(0, m.index).split('\n').length;
      problems.push(
        `unrecognized ${m[1]}() call in ${file}:${line}: first argument \`${arg.split('\n')[0].slice(0, 60)}\` ` +
          `is not a literal '/api/...' route; use a literal/template URL so the contract check can verify it`
      );
    }
  }
  return problems;
}

function templateToRegex(p) {
  return new RegExp('^' + p.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\\?\{[^}]+\\?\}/g, '[^/]+') + '$');
}

export function checkRoutes(routes, openapi) {
  const errors = [];
  const paths = openapi.paths ?? {};
  const seen = new Set();
  const verified = [];
  for (const r of routes) {
    const key = `${r.method.toUpperCase()} ${r.path}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const probe = r.path.replace(/\{\}/g, 'x');
    const match = Object.keys(paths).find((p) => p === r.path || templateToRegex(p).test(probe));
    if (!match) {
      errors.push(`route ${key} (${r.file}): path not in OpenAPI`);
    } else if (!paths[match][r.method]) {
      errors.push(
        `route ${key} (${r.file}): method missing on ${match} (has ${Object.keys(paths[match]).join(', ')})`
      );
    } else {
      verified.push(`${r.method.toUpperCase()} ${match}`);
    }
  }
  return { errors, verified };
}

/** Parse top-level fields of `interface Name [extends A, B] { ... }`, following local extends. */
export function parseInterfaces(sources) {
  const all = sources.map((s) => s.text).join('\n');
  const raw = new Map();
  const re = /(?:export\s+)?interface\s+(\w+)(?:\s+extends\s+([\w\s,<>]+?))?\s*\{/g;
  for (const m of all.matchAll(re)) {
    let depth = 1;
    let i = m.index + m[0].length;
    const start = i;
    while (i < all.length && depth > 0) {
      const c = all[i];
      if (c === '{' || c === '(' || c === '[') depth++;
      else if (c === '}' || c === ')' || c === ']') depth--;
      i++;
    }
    const body = all.slice(start, i - 1);
    const fields = new Map();
    let d = 0;
    let line = '';
    const flush = () => {
      const fm = line.match(/^\s*(?:readonly\s+)?(\w+)(\?)?\s*:/);
      if (fm) fields.set(fm[1], { optional: !!fm[2] });
      line = '';
    };
    for (const c of body.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')) {
      if ('{(['.includes(c)) d++;
      if ('})]'.includes(c)) d--;
      if (d === 0 && (c === ';' || c === '\n')) flush();
      else line += c;
    }
    flush();
    const parents = (m[2] ?? '').split(',').map((s) => s.trim()).filter(Boolean);
    raw.set(m[1], { fields, parents });
  }
  const resolveIface = (name, stack = []) => {
    const entry = raw.get(name);
    if (!entry || stack.includes(name)) return null;
    const merged = new Map();
    for (const p of entry.parents) {
      const pf = resolveIface(p, [...stack, name]);
      if (pf) for (const [k, v] of pf) merged.set(k, v);
    }
    for (const [k, v] of entry.fields) merged.set(k, v);
    return merged;
  };
  const out = new Map();
  for (const name of raw.keys()) out.set(name, resolveIface(name));
  return out;
}

export function checkSchemas(interfaces, openapi, map = SCHEMA_MAP) {
  const errors = [];
  const info = [];
  const verified = [];
  const schemas = openapi.components?.schemas ?? {};
  for (const [tsName, schemaName] of Object.entries(map)) {
    const ts = interfaces.get(tsName);
    const schema = schemas[schemaName];
    if (!ts) { errors.push(`schema ${schemaName}: TS interface ${tsName} not found in src/api`); continue; }
    if (!schema) { errors.push(`schema ${schemaName}: missing from OpenAPI components (TS ${tsName})`); continue; }
    const props = Object.keys(schema.properties ?? {});
    const required = new Set(schema.required ?? []);
    const tsFields = [...ts.keys()];
    const extra = tsFields.filter((f) => !props.includes(f));
    const missingRequired = [...required].filter((f) => !ts.has(f));
    const optionalInTsButRequired = [...required].filter((f) => ts.get(f)?.optional);
    const ignored = props.filter((p) => !ts.has(p) && !required.has(p));
    if (extra.length) errors.push(`schema ${schemaName} (TS ${tsName}): TS fields not in OpenAPI: ${extra.join(', ')}`);
    if (missingRequired.length)
      errors.push(`schema ${schemaName} (TS ${tsName}): OpenAPI required fields missing in TS: ${missingRequired.join(', ')}`);
    if (optionalInTsButRequired.length)
      info.push(`schema ${schemaName}: required in OpenAPI but optional in TS: ${optionalInTsButRequired.join(', ')}`);
    if (ignored.length) info.push(`schema ${schemaName}: optional OpenAPI fields unused by TS: ${ignored.join(', ')}`);
    if (!extra.length && !missingRequired.length) verified.push(`${tsName} -> ${schemaName} (${tsFields.length} fields)`);
  }
  return { errors, info, verified };
}

export function readDomainSources() {
  return [{ file: 'types.ts', text: readFileSync(DOMAIN_TYPES_FILE, 'utf8') }];
}

export function runContractCheck(openapi = exportOpenApi(), sources = readApiSources(), domainSources = readDomainSources()) {
  const routes = extractRoutes(sources);
  const routeResult = checkRoutes(routes, openapi);
  const schemaResult = checkSchemas(parseInterfaces(sources), openapi);
  const domainResult = checkSchemas(parseInterfaces(domainSources), openapi, DOMAIN_SCHEMA_MAP);
  const errors = [...findUnrecognizedCalls(sources), ...routeResult.errors, ...schemaResult.errors, ...domainResult.errors];
  if (routes.length === 0) errors.push('no frontend API routes extracted from src/api (parser drift?)');
  return {
    ok: errors.length === 0,
    errors,
    info: [...schemaResult.info, ...domainResult.info],
    routes: routeResult.verified,
    schemas: schemaResult.verified,
    domainSchemas: domainResult.verified,
    openapiPathCount: Object.keys(openapi.paths ?? {}).length,
    openapiSchemaCount: Object.keys(openapi.components?.schemas ?? {}).length,
  };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  let result;
  try {
    result = runContractCheck();
  } catch (err) {
    console.error(`[api-contracts] failed to export/parse OpenAPI: ${err.stderr || err.message}`);
    process.exit(1);
  }
  const tag = '[api-contracts]';
  console.log(`${tag} OpenAPI SSOT: ${result.openapiPathCount} paths, ${result.openapiSchemaCount} schemas`);
  for (const line of result.info) console.log(`${tag} info: ${line}`);
  if (!result.ok) {
    for (const e of result.errors) console.error(`${tag} MISMATCH: ${e}`);
    console.error(`${tag} FAILED with ${result.errors.length} mismatch(es)`);
    process.exit(1);
  }
  for (const r of result.routes) console.log(`${tag}   route  ${r}`);
  for (const s of result.schemas) console.log(`${tag}   schema ${s}`);
  for (const s of result.domainSchemas) console.log(`${tag}   domain ${s}`);
  console.log(`${tag} OK: ${result.routes.length} frontend routes and ${result.schemas.length} schemas match OpenAPI`);
}
