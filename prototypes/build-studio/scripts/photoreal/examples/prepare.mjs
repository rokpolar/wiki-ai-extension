// Resolve each unique part once and keep optimized copies outside public/models.
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { basename } from 'node:path';
import { fileURLToPath } from 'node:url';

const local = path => fileURLToPath(new URL(path, import.meta.url));
const models = new Set();
for (const file of ['terra.json', 't1.json', 't1-wired.json', 'z20-loki.json', 'z20-focus.json']) {
  const { base, mounts } = JSON.parse(readFileSync(local(file), 'utf8'));
  for (const part of [base, ...mounts.map(m => m.glb)]) {
    models.add(local('../../../public/models/' + basename(part)));
  }
}
execFileSync(process.execPath, [local('../lean_glb.mjs'), local('models'), '0.05', ...models],
  { stdio: 'inherit' });
