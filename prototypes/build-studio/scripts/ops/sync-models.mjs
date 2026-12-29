#!/usr/bin/env node
/**
 * Unified 3D Model Sync & Publish Pipeline for SFFWiki Build Studio + Wiki Turntables.
 *
 * Bridges the full chain whenever a new or updated .glb model is added:
 *   1. Audit local `public/models/*.glb`, `public/previews/*.webp`, and `sffwiki_seed.json`
 *   2. Run backend pytest, frontend Vitest, and production Vite build
 *   3. Check (read-only) that MediaWiki:Common.js loads `/build-studio/embed-loader.js`; abort before
 *      any upload or deploy if it does not. This script never edits wiki pages.
 *   4. Only with `--release` (or `R2_RELEASE`): upload GLB & Basis assets to that Cloudflare R2 release (`models.sffwiki.org`)
 *      and build the site to load them from there. Published files are cached as immutable, so a changed
 *      file needs a new release name; without `--force-r2` the script refuses to overwrite one.
 *      Without a release, models ship in `dist/` and load from the site itself, as production does.
 *   5. Deploy backend (`app/`, `data/`, `deploy/`) + frontend (`dist/`, `previews/`) to `sffwiki`
 *   6. Run live E2E checks across Build Studio catalog, R2 CDN, previews, and every Wiki article's
 *      `asset-by-page` turntable endpoint.
 *
 * Usage:
 *   node scripts/ops/sync-models.mjs                 # dry-run audit + local checks
 *   node scripts/ops/sync-models.mjs --execute       # full publish (server + live E2E verify)
 *   node scripts/ops/sync-models.mjs --execute --release v13   # same, with models served from R2
 *   node scripts/ops/sync-models.mjs --verify-live   # live E2E check only (no upload/deploy)
 *   node scripts/ops/sync-models.mjs --execute --skip-tests
 */
import { execFileSync, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, realpathSync, statSync } from 'node:fs';
import { extname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(fileURLToPath(new URL('../..', import.meta.url)));
const REPO_ROOT = resolve(ROOT, '..', '..');
const PUBLIC_DIR = join(ROOT, 'public');
const MODELS_DIR = join(PUBLIC_DIR, 'models');
const PREVIEWS_DIR = join(PUBLIC_DIR, 'previews');
const SEED_PATH = join(ROOT, 'backend', 'data', 'sffwiki_seed.json');

const DEFAULT_R2_REMOTE = process.env.R2_REMOTE || 'r2:sffwiki-studio-assets';
const DEFAULT_R2_DOMAIN = (process.env.R2_DOMAIN || 'https://models.sffwiki.org').replace(/\/+$/, '');
const DEFAULT_RELEASE = process.env.R2_RELEASE || null;
const DEFAULT_SITE_URL = (process.env.SFFWIKI_SITE_URL || 'https://sffwiki.org').replace(/\/+$/, '');
const DEFAULT_SSH_HOST = process.env.SFFWIKI_SSH_HOST || 'sffwiki';
const DEFAULT_REMOTE_DIR = process.env.SFFWIKI_REMOTE_DIR || '/home/ubuntu/projects/wiki_studio_extension';
const IMMUTABLE_CC = 'public, max-age=31536000, immutable';

const COMMON_JS_TITLE = 'MediaWiki:Common.js';
const EMBED_LOADER_PATH = '/build-studio/embed-loader.js';
const COMMON_JS_READ_COMMAND = `sudo docker exec sffwiki php maintenance/run.php getText '${COMMON_JS_TITLE}'`;

const MIME_BY_EXT = {
  '.glb': 'model/gltf-binary',
  '.wasm': 'application/wasm',
  '.js': 'application/javascript; charset=utf-8',
  '.ktx2': 'image/ktx2',
  '.hdr': 'application/octet-stream',
};

function parseArgs(argv) {
  const opts = {
    execute: false,
    verifyLive: false,
    forceR2: false,
    skipTests: false,
    skipBuild: false,
    r2Remote: DEFAULT_R2_REMOTE,
    r2Domain: DEFAULT_R2_DOMAIN,
    release: DEFAULT_RELEASE,
    siteUrl: DEFAULT_SITE_URL,
    sshHost: DEFAULT_SSH_HOST,
    remoteDir: DEFAULT_REMOTE_DIR,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--execute') opts.execute = true;
    else if (a === '--dry-run') opts.execute = false;
    else if (a === '--verify-live') opts.verifyLive = true;
    else if (a === '--force-r2') opts.forceR2 = true;
    else if (a === '--skip-tests') opts.skipTests = true;
    else if (a === '--skip-build') opts.skipBuild = true;
    else if (a === '--remote' && argv[i + 1]) opts.r2Remote = argv[++i];
    else if (a === '--domain' && argv[i + 1]) opts.r2Domain = argv[++i].replace(/\/+$/, '');
    else if (a === '--release') {
      opts.release = argv[++i];
      if (!opts.release || opts.release.startsWith('--')) throw new Error('--release needs a name, e.g. --release v13');
    }
    else if (a === '--ssh-host' && argv[i + 1]) opts.sshHost = argv[++i];
  }
  return opts;
}

/** Where the deployed site loads models from: an explicit R2 release, otherwise the site itself. */
export function modelBaseUrl({ release, r2Domain, siteUrl }) {
  return release ? `${r2Domain}/releases/${release}` : `${siteUrl}/build-studio`;
}

/**
 * True only when R2 reports the same content: a plain R2 ETag is the MD5 of the object. Size alone misses edits
 * that keep the length, and a multipart ETag proves nothing, so both count as different.
 */
export function sameContent(etag, bytes) {
  return (etag ?? '').replace(/^W\//, '').replace(/"/g, '') === createHash('md5').update(bytes).digest('hex');
}

/**
 * The conflict check reads the public URL, so the write itself must also be safe: `If-None-Match: *` makes R2
 * create the object only if it does not exist, even when two publishes race. Needs an rclone that forwards the
 * header (checked with 1.75). `--ignore-times` always sends the file instead of letting rclone skip it.
 */
export function uploadArgs({ fullPath, contentType }, dest, force = false) {
  return [
    'copyto',
    fullPath,
    dest,
    '--ignore-times',
    ...(force ? [] : ['--header-upload', 'If-None-Match: *']),
    '--header-upload',
    `Content-Type: ${contentType}`,
    '--header-upload',
    `Cache-Control: ${IMMUTABLE_CC}`,
  ];
}

function run(cmd, args, cwd = ROOT, extraEnv = {}) {
  execFileSync(cmd, args, {
    cwd,
    stdio: 'inherit',
    env: { ...process.env, ...extraEnv },
  });
}

function sshArgs() {
  const home = process.env.HOME || '';
  const args = ['-o', 'BatchMode=yes'];
  if (home && existsSync(join(home, '.ssh', 'config'))) {
    args.push('-F', join(home, '.ssh', 'config'));
  }
  if (home && existsSync(join(home, '.ssh', 'known_hosts'))) {
    args.push('-o', `UserKnownHostsFile=${join(home, '.ssh', 'known_hosts')}`);
  }
  return args;
}

function findPython() {
  const venvPy = join(REPO_ROOT, '.venv', 'bin', 'python');
  if (existsSync(venvPy)) return venvPy;
  return 'python3';
}

function findPytest() {
  const venvPytest = join(REPO_ROOT, '.venv', 'bin', 'pytest');
  if (existsSync(venvPytest)) return venvPytest;
  return 'pytest';
}

function loadSeedInventory() {
  const seed = JSON.parse(readFileSync(SEED_PATH, 'utf-8'));
  const items = [];
  for (const c of seed.cases || []) {
    if (c.glbUrl) {
      items.push({
        kind: 'case',
        id: c.id,
        name: c.name,
        category: 'case',
        wikiTitle: c.wikiTitle || c.name,
        glbUrl: c.glbUrl,
        radiatorGlbUrl: null,
      });
    }
  }
  for (const p of seed.parts || []) {
    if (p.modelTier === 'glb' && p.glbUrl) {
      const isGeneric = Boolean(p.isGeneric);
      items.push({
        kind: 'part',
        id: p.id,
        name: p.name,
        category: p.category,
        isGeneric,
        wikiTitle: isGeneric ? null : (p.wikiTitle || p.name.replace(/★/g, '').trim()),
        glbUrl: p.glbUrl,
        radiatorGlbUrl: p.radiatorGlbUrl || null,
      });
    }
  }
  return items;
}

const STUDIO_ENVIRONMENT_GLBS = new Set([
  'Odyssey-OLED-G8-32.glb',
  'Razer-Huntsman-V3-HE-TKL.glb',
  'Daylight-Oak-Desk.glb',
  'Daylight-Creator-Monitor.glb',
  'Daylight-Laptop-Stand.glb',
  'Daylight-Compact-Keyboard.glb',
  'Daylight-Wireless-Mouse.glb',
  'Daylight-Gamepad-Dock.glb',
]);

function auditLocalAssets(items) {
  console.log('\n[1/5] Auditing local GLB models, previews, and sffwiki_seed.json...');
  const referenced = new Set();
  const missingFiles = [];
  const missingWikiTitles = [];
  const previewReport = [];

  for (const item of items) {
    for (const rel of [item.glbUrl, item.radiatorGlbUrl].filter(Boolean)) {
      if (!rel.startsWith('/models/')) continue;
      const fname = rel.slice('/models/'.length);
      referenced.add(fname);
      const localPath = join(MODELS_DIR, fname);
      if (!existsSync(localPath)) {
        missingFiles.push(`${item.id} -> ${rel}`);
      }
    }
    if (!item.wikiTitle && !item.isGeneric) {
      missingWikiTitles.push(item.id);
    }
    const stem = item.glbUrl.replace(/^\/models\//, '').replace(/\.glb$/i, '');
    const previewPath = join(PREVIEWS_DIR, `${stem}.webp`);
    previewReport.push({
      id: item.id,
      glb: item.glbUrl,
      hasPreview: existsSync(previewPath),
      wikiTitle: item.wikiTitle,
    });
  }

  const diskGlbs = existsSync(MODELS_DIR)
    ? readdirSync(MODELS_DIR).filter((n) => n.endsWith('.glb')).sort()
    : [];
  const orphans = diskGlbs.filter((f) => !referenced.has(f) && !STUDIO_ENVIRONMENT_GLBS.has(f));

  console.log(`  Seed GLB entries : ${items.length} (${items.filter((i) => i.kind === 'case').length} cases, ${items.filter((i) => i.kind === 'part').length} parts)`);
  console.log(`  Disk GLB files   : ${diskGlbs.length} (${referenced.size} referenced)`);
  console.log(`  Preview WebPs    : ${previewReport.filter((p) => p.hasPreview).length}/${previewReport.length}`);

  if (orphans.length > 0) {
    console.warn(`  [WARN] Unregistered GLB files in public/models/ (not in sffwiki_seed.json):`);
    for (const f of orphans) console.warn(`         - ${f}`);
  }
  if (missingWikiTitles.length > 0) {
    console.warn(`  [WARN] Entries without wikiTitle (won't match wiki articles): ${missingWikiTitles.join(', ')}`);
  }
  if (missingFiles.length > 0) {
    throw new Error(`Missing local GLB files referenced by sffwiki_seed.json:\n  ${missingFiles.join('\n  ')}`);
  }

  // Validate binary GLB header/JSON structure for all referenced GLBs using backend glb_validator.py
  const py = findPython();
  const check = spawnSync(
    py,
    [
      '-c',
      `
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path("backend").resolve()))
from app.glb_validator import _document

models_dir = Path("public/models")
errors = []
for p in sorted(models_dir.glob("*.glb")):
    try:
        doc = _document(p.read_bytes(), 50 * 1024 * 1024)
        if not doc.get("meshes"):
            errors.append(f"{p.name}: no meshes")
    except Exception as exc:
        errors.append(f"{p.name}: {exc}")
if errors:
    print("\\n".join(errors), file=sys.stderr)
    sys.exit(1)
print(f"  GLB parse check  : {len(list(models_dir.glob('*.glb')))} valid")
`,
    ],
    { cwd: ROOT, stdio: 'inherit' }
  );
  if (check.status !== 0) {
    throw new Error('GLB binary validation failed');
  }
}

async function headStatusAndSize(url) {
  try {
    // identity: compressed responses carry no usable content-length
    const res = await fetch(url, { method: 'HEAD', headers: { 'accept-encoding': 'identity' } });
    const len = res.headers.get('content-length');
    return { status: res.status, size: len ? Number(len) : null, etag: res.headers.get('etag') };
  } catch {
    return { status: 0, size: null, etag: null };
  }
}

async function syncR2(opts) {
  if (!opts.release) {
    console.log('\n[3/5] Skipping R2: no --release given, models are served from the site.');
    return;
  }
  const baseUrl = modelBaseUrl(opts);
  console.log(`\n[3/5] Syncing public/{models,basis} to Cloudflare R2 (${opts.r2Remote}/releases/${opts.release})...`);

  const files = [];
  for (const subdir of ['models', 'basis']) {
    const dir = join(PUBLIC_DIR, subdir);
    if (!existsSync(dir)) continue;
    for (const name of readdirSync(dir).sort()) {
      const ext = extname(name).toLowerCase();
      if (!(ext in MIME_BY_EXT)) continue;
      const fullPath = join(dir, name);
      const st = statSync(fullPath);
      if (!st.isFile()) continue;
      files.push({
        relPath: `${subdir}/${name}`,
        fullPath,
        bytes: st.size,
        contentType: MIME_BY_EXT[ext],
      });
    }
  }

  const pending = [];
  const conflicts = [];
  let uploaded = 0;
  let skipped = 0;
  for (const f of files) {
    const publicUrl = `${baseUrl}/${f.relPath}`;
    if (!opts.forceR2) {
      const remote = await headStatusAndSize(publicUrl);
      if (remote.status === 200 && sameContent(remote.etag, readFileSync(f.fullPath))) {
        skipped++;
        continue;
      }
      if (remote.status === 200) {
        conflicts.push(f.relPath);
        continue;
      }
      if (remote.status !== 404) throw new Error(`Could not check ${publicUrl} (HTTP ${remote.status}). Nothing was uploaded.`);
    }
    pending.push(f);
  }
  if (conflicts.length > 0) {
    throw new Error(
      `Release ${opts.release} already has ${conflicts.length} file(s) that differ or cannot be compared; nothing was uploaded:\n` +
        `  ${conflicts.join('\n  ')}\nPublish under a new --release name.`
    );
  }
  for (const f of pending) {
    const dest = `${opts.r2Remote.replace(/\/+$/, '')}/releases/${opts.release}/${f.relPath}`;
    console.log(`  ↑ Upload ${f.relPath} (${(f.bytes / 1024).toFixed(1)} KB) -> ${dest}`);
    if (opts.execute) {
      run('rclone', uploadArgs(f, dest, opts.forceR2));
      uploaded++;
    }
  }
  console.log(`  R2 summary: ${uploaded} uploaded, ${skipped} already up-to-date (${files.length} total)`);
}

function capture(cmd, args) {
  return spawnSync(cmd, args, {
    encoding: 'utf-8',
    stdio: ['ignore', 'pipe', 'pipe'],
    maxBuffer: 16 * 1024 * 1024,
    timeout: 60_000,
  });
}

export class CommonJsCheckError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'CommonJsCheckError';
    this.code = code;
  }
}

/** True when a string literal outside of JS comments references the embed loader. */
function hasEmbedLoaderHook(source) {
  const commentsAndStrings =
    /\/\/.*|\/\*[\s\S]*?(?:\*\/|$)|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`/g;
  return (source.match(commentsAndStrings) || []).some(
    (token) => !token.startsWith('/') && token.includes(EMBED_LOADER_PATH)
  );
}

/**
 * Read-only check that MediaWiki:Common.js loads the turntable embed script.
 *
 * Throws CommonJsCheckError (READ_FAILED | EMPTY_BODY | LOADER_MISSING) and never edits the page:
 * MediaWiki's edit command replaces the whole page, so an automatic repair could wipe other site
 * scripts. Errors omit command output because it may contain the page body.
 *
 * @param exec spawnSync-like `(cmd, args) => { status, signal, error, stdout }`
 */
export function verifyCommonJsLoader({ sshHost }, exec = capture) {
  const result = exec('ssh', [...sshArgs(), sshHost, COMMON_JS_READ_COMMAND]);

  if (result.error || result.status !== 0) {
    const reason = result.error?.code || result.signal || `exit ${result.status}`;
    throw new CommonJsCheckError(
      'READ_FAILED',
      `Could not read ${COMMON_JS_TITLE} via ${sshHost} (${reason}). ` +
        'Check SSH access, the sffwiki container and that the page exists, then retry. The page was not modified.'
    );
  }

  const body = result.stdout ?? '';
  if (!body.trim()) {
    throw new CommonJsCheckError(
      'EMPTY_BODY',
      `${COMMON_JS_TITLE} is empty. Check the page history and restore the correct revision in the wiki, ` +
        'then retry. The page was not modified.'
    );
  }

  if (!hasEmbedLoaderHook(body)) {
    throw new CommonJsCheckError(
      'LOADER_MISSING',
      `${COMMON_JS_TITLE} does not load ${EMBED_LOADER_PATH}. ` +
        'As an interface admin, open the page in the wiki editor, keep the existing content, and add this line:\n' +
        `  mw.loader.load('${EMBED_LOADER_PATH}?v=4');\n` +
        'Then retry. The page was not modified.'
    );
  }

  console.log(`  ${COMMON_JS_TITLE} embed-loader hook: ACTIVE`);
}

function deployToServer(opts) {
  console.log(`\n[4/5] Deploying Build Studio backend + dist + previews to ${opts.sshHost}:${opts.remoteDir}...`);
  const rsh = `ssh ${sshArgs().join(' ')}`;
  const rsyncBase = (src, dest, extra = []) =>
    run('rsync', ['-az', ...extra, src, `${opts.sshHost}:${dest}`], ROOT, { RSYNC_RSH: rsh });

  rsyncBase(
    join(ROOT, 'backend', 'app') + '/',
    `${opts.remoteDir}/backend/app/`,
    ['--delete', '--exclude=__pycache__', '--exclude=*.pyc']
  );
  rsyncBase(join(ROOT, 'backend', 'data', 'sffwiki_seed.json'), `${opts.remoteDir}/backend/data/sffwiki_seed.json`);
  rsyncBase(
    join(ROOT, 'backend', 'data', 'asset_compat_rules.json'),
    `${opts.remoteDir}/backend/data/asset_compat_rules.json`
  );
  rsyncBase(join(ROOT, 'deploy', 'Dockerfile'), `${opts.remoteDir}/Dockerfile`);
  rsyncBase(join(ROOT, 'dist') + '/', `${opts.remoteDir}/dist/`, ['--delete']);

  run('ssh', [
    ...sshArgs(),
    opts.sshHost,
    `cd ${opts.remoteDir} && sudo docker compose up -d --build && ` +
      `sudo docker ps --filter name=studio_extension_api --format 'table {{.Names}}\\t{{.Status}}'`,
  ]);
}

async function waitForHealth(siteUrl, retries = 15) {
  const url = `${siteUrl}/build-studio/api/studio/health`;
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(url);
      if (res.ok) return await res.json();
    } catch {
      // retry while uvicorn boots
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error(`Health check failed after ${retries}s: ${url}`);
}

async function verifyLive(opts, items) {
  const modelBase = modelBaseUrl(opts);
  console.log(`\n[5/5] Verifying live Build Studio + models + Individual Wiki Turntables (${opts.siteUrl})...`);

  const health = await waitForHealth(opts.siteUrl);
  console.log(`  Health  : ${JSON.stringify(health)}`);

  const catRes = await fetch(`${opts.siteUrl}/build-studio/api/studio/catalog`);
  if (!catRes.ok) throw new Error(`Catalog HTTP ${catRes.status}`);
  const cat = await catRes.json();
  const liveCaseIds = new Set((cat.cases || []).map((c) => c.id));
  const liveGlbPartIds = new Set(
    (cat.parts || []).filter((p) => p.modelTier === 'glb' && p.glbUrl).map((p) => p.id)
  );

  const failures = [];
  console.log('\n  Model Sync Verification Matrix:');
  for (const item of items) {
    const inStudio = item.kind === 'case' ? liveCaseIds.has(item.id) : liveGlbPartIds.has(item.id);
    if (!inStudio) failures.push(`Not in live Build Studio catalog: ${item.id}`);

    const r2Url = `${modelBase}${item.glbUrl}`;
    const r2 = await headStatusAndSize(r2Url);
    if (r2.status !== 200) failures.push(`Model HTTP ${r2.status}: ${r2Url}`);

    if (item.radiatorGlbUrl) {
      const radUrl = `${modelBase}${item.radiatorGlbUrl}`;
      const rad = await headStatusAndSize(radUrl);
      if (rad.status !== 200) failures.push(`Model HTTP ${rad.status}: ${radUrl}`);
    }

    let lookup = { found: false, previewUrl: null };
    if (item.isGeneric || !item.wikiTitle) {
      const stem = item.glbUrl.replace(/^\/models\//, '').replace(/\.glb$/i, '');
      lookup = { found: true, previewUrl: `/previews/${stem}.webp` };
    } else {
      const lookupUrl = `${opts.siteUrl}/build-studio/api/studio/asset-by-page?title=${encodeURIComponent(item.wikiTitle)}`;
      const lookupRes = await fetch(lookupUrl);
      lookup = lookupRes.ok ? await lookupRes.json() : { found: false };
      if (!lookup.found) {
        failures.push(`Wiki turntable lookup failed (found:false) for "${item.wikiTitle}" (${item.id})`);
      }
    }

    let previewStatus = '-';
    if (lookup.previewUrl) {
      const pUrl = `${opts.siteUrl}/build-studio${lookup.previewUrl}`;
      const p = await headStatusAndSize(pUrl);
      // FastAPI StaticFiles supports GET; fallback if HEAD isn't allowed
      if (p.status === 200) {
        previewStatus = '200';
      } else {
        const g = await fetch(pUrl);
        previewStatus = String(g.status);
        if (g.status !== 200) failures.push(`Preview HTTP ${g.status}: ${pUrl}`);
      }
    }

    const wikiLabel = item.isGeneric || !item.wikiTitle
      ? '(generic — no wiki page)'
      : `${opts.siteUrl}/index.php/${encodeURIComponent(item.wikiTitle.replace(/ /g, '_')).replace(/%2F/gi, '/')}`;
    const wikiCol = item.isGeneric || !item.wikiTitle ? 'n/a' : (lookup.found ? 'yes' : 'NO ');
    const okMark = inStudio && r2.status === 200 && lookup.found ? 'OK ' : 'ERR';
    console.log(
      `  [${okMark}] ${item.id.padEnd(28)} | studio:${inStudio ? 'yes' : 'NO '} | model:${r2.status} | wiki-embed:${wikiCol} | preview:${previewStatus.padEnd(3)} | ${wikiLabel}`
    );
  }

  if (failures.length > 0) {
    throw new Error(`Live verification failed (${failures.length} issue(s)):\n  - ${failures.join('\n  - ')}`);
  }
  console.log(`\nAll ${items.length} GLB models verified across Build Studio, model files, and Wiki Turntables!`);
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const items = loadSeedInventory();

  if (opts.verifyLive) {
    await verifyLive(opts, items);
    return;
  }

  if (opts.execute && opts.skipBuild) {
    throw new Error('--skip-build cannot be used with --execute: dist/ may have been built for another release.');
  }

  auditLocalAssets(items);

  if (!opts.skipTests) {
    console.log('\n[2/5] Running backend pytest + frontend Vitest + production Vite build...');
    run(findPytest(), ['-q'], join(ROOT, 'backend'));
    run('npm', ['test'], ROOT);
  } else {
    console.log('\n[2/5] Skipping tests (--skip-tests); running production Vite build...');
  }

  if (!opts.skipBuild) {
    run('npm', ['run', 'build'], ROOT, {
      VITE_BASE: '/build-studio/',
      // Empty, not unset: Vite would otherwise fall back to a value left in an .env file
      VITE_MODEL_BASE_URL: opts.release ? modelBaseUrl(opts) : '',
    });
  }

  if (!opts.execute) {
    await syncR2(opts);
    console.log('\nDry-run complete. Re-run with `--execute` (or `npm run publish:models`) to deploy Build Studio, and verify all Wiki turntables live.');
    return;
  }

  verifyCommonJsLoader(opts);
  await syncR2(opts);
  deployToServer(opts);
  await verifyLive(opts, items);
}

/** Compares real paths so the CLI still runs when invoked through a symlinked directory. */
export function isCliEntry(moduleUrl, argvPath) {
  if (!argvPath || !existsSync(argvPath)) return false;
  return realpathSync(fileURLToPath(moduleUrl)) === realpathSync(argvPath);
}

if (isCliEntry(import.meta.url, process.argv[1])) {
  main().catch((err) => {
    console.error('\n[sync-models] ERROR:', err.message || err);
    process.exit(1);
  });
}
