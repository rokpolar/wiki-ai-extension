import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import { validateGlbBuffer } from '../../src/engine/domain/glbValidator';

it.each(['nh-d12l', 'cm-atmos-240', 'cm-atmos-240-white'])('validates the mounted cooler %s', async id => {
  const part = seed.parts.find(p => p.id === id)!;
  const aio = part.specs.coolerStyle === 'aio';
  const path = 'public' + part.glbUrl;
  const report = await validateGlbBuffer(new Uint8Array(readFileSync(path)).buffer, path, aio ? 'aio' : 'cooler', {
    widthMm: part.specs.widthMm, heightMm: part.specs.heightMm, depthMm: part.specs.lengthMm,
  });
  try {
    expect(report.verdict, JSON.stringify(report.checks)).toBe('pass');
    if (aio) {
      for (const n of [1, 2]) expect(report.sceneRoot.getObjectByName('port_tube_' + n)?.type).toBe('Object3D');
    }
  } finally {
    report.dispose();
  }
});

it.each(['cm-atmos-240', 'cm-atmos-240-white'])('loads the twin-fan stack and hose ends for %s', async id => {
  const part = seed.parts.find(p => p.id === id)!;
  const path = 'public' + part.radiatorGlbUrl;
  // The radiator is an auxiliary mesh, so use the cooler envelope checks without pump ports.
  const report = await validateGlbBuffer(new Uint8Array(readFileSync(path)).buffer, path, 'cooler', {
    widthMm: 120, heightMm: 52.2, depthMm: 277,
  });
  try {
    // Radiators carry rad.240.v1 rather than cooler.cpu.v1; verify all other checks pass and the datum is rad.240.v1.
    const nonDatum = report.checks.filter(c => c.id !== 'datum');
    expect(nonDatum.every(c => c.severity === 'pass'), JSON.stringify(nonDatum)).toBe(true);
    const mate = report.sceneRoot.getObjectByName('mate_primary');
    expect(mate?.userData?.mountInterface).toBe('rad.240.v1');
    for (const n of [1, 2]) expect(report.sceneRoot.getObjectByName('port_rad_' + n)?.type).toBe('Object3D');
  } finally {
    report.dispose();
  }
});
