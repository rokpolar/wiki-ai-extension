#!/usr/bin/env node
/**
 * Cloudflare R2 versioned asset publisher for SFFWiki 3D Build Studio.
 *
 * Scans `public/models` (.glb) and `public/basis` (.js/.wasm), computes SHA-256
 * hashes, validates MIME types, and either prints the dry-run release plan
 * (default) or uploads to an R2 bucket via `rclone` (or `wrangler`) with
 * `Cache-Control: public, max-age=31536000, immutable`.
 *
 * Usage:
 *   node scripts/ops/publish-r2.mjs --release v1 --domain https://assets.sffwiki.org
 *   node scripts/ops/publish-r2.mjs --release v1 --domain https://assets.sffwiki.org \
 *     --remote r2:sffwiki-studio-assets --execute
 */
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { extname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(fileURLToPath(new URL('../..', import.meta.url)));
const PUBLIC_DIR = join(ROOT, 'public');
const IMMUTABLE_CC = 'public, max-age=31536000, immutable';

const MIME_BY_EXT = {
  '.glb': 'model/gltf-binary',
  '.wasm': 'application/wasm',
  '.js': 'application/javascript; charset=utf-8',
  '.ktx2': 'image/ktx2',
  '.hdr': 'application/octet-stream',
};

function parseArgs(argv) {
  const opts = {
    release: 'v1',
    domain: 'https://assets.sffwiki.org',
    remote: process.env.R2_REMOTE || '',
    execute: false,
    manifestOut: '',
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--release' && argv[i + 1]) opts.release = argv[++i];
    else if (a === '--domain' && argv[i + 1]) opts.domain = argv[++i];
    else if (a === '--remote' && argv[i + 1]) opts.remote = argv[++i];
    else if (a === '--manifest' && argv[i + 1]) opts.manifestOut = argv[++i];
    else if (a === '--execute') opts.execute = true;
    else if (a === '--dry-run') opts.execute = false;
  }
  if (!/^[A-Za-z0-9._-]+$/.test(opts.release)) {
    throw new Error(`Invalid --release tag: ${opts.release}`);
  }
  opts.domain = opts.domain.replace(/\/+$/, '');
  return opts;
}

function collectAssets() {
  const entries = [];
  for (const subdir of ['models', 'basis']) {
    const dir = join(PUBLIC_DIR, subdir);
    let names;
    try {
      names = readdirSync(dir).sort();
    } catch {
      continue;
    }
    for (const name of names) {
      const ext = extname(name).toLowerCase();
      if (!(ext in MIME_BY_EXT)) continue; // skip .gz/.br/temp files
      const fullPath = join(dir, name);
      const st = statSync(fullPath);
      if (!st.isFile()) continue;
      const buf = readFileSync(fullPath);
      const sha256 = createHash('sha256').update(buf).digest('hex');
      entries.push({
        relPath: `${subdir}/${name}`,
        fullPath,
        bytes: st.size,
        contentType: MIME_BY_EXT[ext],
        sha256,
      });
    }
  }
  return entries;
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  const assets = collectAssets();
  if (assets.length === 0) {
    throw new Error(`No uploadable assets found under ${PUBLIC_DIR}/{models,basis}`);
  }

  const totalBytes = assets.reduce((sum, a) => sum + a.bytes, 0);
  const baseUrl = `${opts.domain}/releases/${opts.release}`;

  console.log(`SFFWiki Build Studio — Cloudflare R2 Release (${opts.execute ? 'EXECUTE' : 'DRY-RUN'})`);
  console.log(`  Release prefix : releases/${opts.release}`);
  console.log(`  Public Base URL: ${baseUrl}`);
  console.log(`  Assets         : ${assets.length} files (${(totalBytes / 1024 / 1024).toFixed(2)} MB)\n`);

  for (const a of assets) {
    const key = `releases/${opts.release}/${a.relPath}`;
    console.log(
      `  • ${key.padEnd(42)} ${String((a.bytes / 1024).toFixed(1)).padStart(8)} KB  ${a.contentType}  sha256:${a.sha256.slice(0, 12)}`
    );
    if (opts.execute) {
      if (!opts.remote) {
        throw new Error('--execute requires --remote <rcloneRemote:bucket> (or R2_REMOTE env var)');
      }
      const dest = `${opts.remote.replace(/\/+$/, '')}/${key}`;
      execFileSync(
        'rclone',
        [
          'copyto',
          a.fullPath,
          dest,
          '--header-upload',
          `Content-Type: ${a.contentType}`,
          '--header-upload',
          `Cache-Control: ${IMMUTABLE_CC}`,
        ],
        { stdio: 'inherit' }
      );
    }
  }

  const manifest = {
    release: opts.release,
    baseUrl,
    cacheControl: IMMUTABLE_CC,
    totalBytes,
    generatedAt: new Date().toISOString(),
    files: assets.map(({ relPath, bytes, contentType, sha256 }) => ({
      path: relPath,
      url: `${baseUrl}/${relPath}`,
      bytes,
      contentType,
      sha256,
    })),
  };

  if (opts.manifestOut) {
    writeFileSync(opts.manifestOut, JSON.stringify(manifest, null, 2) + '\n', 'utf-8');
    console.log(`\nManifest written to ${opts.manifestOut}`);
  }

  console.log('\nNext step — build frontend pointing models & basis to R2:');
  console.log(`  VITE_BASE=/build-studio/ VITE_MODEL_BASE_URL=${baseUrl} npm run build`);
  console.log('\nCORS policy template: deploy/r2-cors.json');
}

main();
