import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { build } from 'vite';
await build({
  configFile: false, publicDir: false,
  build: {
    target: 'node20', outDir: 'dist/motion',
    lib: { entry: 'scripts/ops/check-case-motion.mjs', formats: ['es'], fileName: () => 'check.mjs' },
    rollupOptions: { external: ['node:fs'] },
  },
});

if (process.argv.includes('--catalog')) {
  const { cases } = JSON.parse(readFileSync('backend/data/sffwiki_seed.json'));
  for (const { id, glbUrl } of cases) {
    const file = 'dist' + glbUrl;
    if (!glbUrl.startsWith('/models/') || !existsSync(file)) throw Error('Missing case ' + id);
    execFileSync(process.execPath, ['dist/motion/check.mjs', id, '--normalize', file],
      { input: readFileSync(file), stdio: ['pipe', 'inherit', 'inherit'] });
  }
}
