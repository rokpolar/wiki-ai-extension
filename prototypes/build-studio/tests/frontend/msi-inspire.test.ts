import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import { validateGlbBuffer } from '../../src/engine/domain/glbValidator';

it('loads the MSI INSPIRE with a single native 16-pin socket', async () => {
  const id = 'msi-rtx-5080-inspire-3x-oc';
  const card = seed.parts.find(p => p.id === id)!;
  expect(card.glbTransform).toBeUndefined();
  const path = 'public' + card.glbUrl;
  const bytes = new Uint8Array(readFileSync(path));
  const report = await validateGlbBuffer(bytes.buffer, path, 'gpu', {
    widthMm: card.specs.widthMm, heightMm: card.specs.heightMm, depthMm: card.specs.lengthMm,
  });
  try {
    expect(report.verdict, JSON.stringify(report.checks)).toBe('pass');
    const ports = report.sceneRoot.getObjectsByProperty('name', 'port_12v2x6');
    expect(ports).toHaveLength(1);
    expect(ports[0].type).toBe('Object3D');
    expect(ports[0].position.toArray().map(v => Math.round(v * 10000))).toEqual([-1067, -60, 605]);
    expect(card.specs).toMatchObject({ slots: 2.5, tdpW: 360, recommendedPsuW: 850 });
    expect(report.sceneRoot.getObjectByName('port_pcie8')).toBeUndefined();
  } finally {
    report.dispose();
  }
});
