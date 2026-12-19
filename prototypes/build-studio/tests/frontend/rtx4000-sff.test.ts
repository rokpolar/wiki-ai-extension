import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import { validateGlbBuffer } from '../../src/engine/domain/glbValidator';

it.each(['rtx-4000-sff-ada', 'radeon-pro-w7500'])('loads slot-powered %s without mount overrides', async (id) => {
  const card = seed.parts.find(p => p.id === id)!;
  expect(card.glbTransform).toBeUndefined();
  const path = 'public' + card.glbUrl;
  const bytes = new Uint8Array(readFileSync(path));
  const report = await validateGlbBuffer(bytes.buffer, path, 'gpu', {
    widthMm: card.specs.widthMm, heightMm: card.specs.heightMm, depthMm: card.specs.lengthMm,
  });
  try {
    expect(report.verdict, JSON.stringify(report.checks)).toBe('pass');
    expect(report.sceneRoot.getObjectByName('port_12v2x6')).toBeUndefined();
    expect(report.sceneRoot.getObjectByName('port_pcie8')).toBeUndefined();
  } finally {
    report.dispose();
  }
});
