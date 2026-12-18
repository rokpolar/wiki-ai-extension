// Run after vite build. Serve these sidecars with gzip_static / brotli_static.
import fs from 'node:fs';
import { gzipSync, brotliCompressSync, constants } from 'node:zlib';

for (const directory of ['dist/models', 'dist/basis']) {
  for (const name of fs.readdirSync(directory)) {
    if (!/\.(glb|wasm|js)$/.test(name)) continue;
    const file = directory + '/' + name;
    const raw = fs.readFileSync(file);
    const gz = gzipSync(raw, { level: 6 });
    const br = brotliCompressSync(raw, { params: { [constants.BROTLI_PARAM_QUALITY]: 6 } });
    fs.writeFileSync(file + '.gz', gz);
    fs.writeFileSync(file + '.br', br);
    console.log(file, raw.length, gz.length, br.length);
  }
}
