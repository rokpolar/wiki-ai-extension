import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import { validateGlbBuffer } from '../../src/engine/domain/glbValidator';

it('validates ENP-7660L and modular ports', async () => {
  const part = seed.parts.find(p => p.id === 'enhance-enp-7660l')!;
  const path = 'public' + part.glbUrl;
  const report = await validateGlbBuffer(new Uint8Array(readFileSync(path)).buffer, path, 'psu', {
    widthMm: part.specs.widthMm, heightMm: part.specs.heightMm, depthMm: part.specs.lengthMm,
  });
  try {
    expect(report.verdict, JSON.stringify(report.checks)).toBe('pass');
    for (const name of ['port_atx24', 'port_gpu_pwr']) {
      expect(report.sceneRoot.getObjectByName(name)?.type).toBe('Object3D');
    }
  } finally {
    report.dispose();
  }
});
