import { Box3, Mesh, Vector3 } from 'three';
import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import { validateGlbBuffer } from '../../src/engine/domain/glbValidator';

it('loads the ROG Astral with a single native 16-pin socket', async () => {
  const id = 'rog-astral-5090';
  const card = seed.parts.find(p => p.id === id)!;
  expect(card.glbTransform).toBeUndefined();
  const path = 'public' + card.glbUrl;
  const bytes = new Uint8Array(readFileSync(path));
  const report = await validateGlbBuffer(bytes.buffer, path, 'gpu', {
    widthMm: card.specs.widthMm, heightMm: card.specs.heightMm, depthMm: card.specs.lengthMm,
  });
  try {
    expect(report.verdict, JSON.stringify(report.checks)).toBe('pass');
    for (let i = 0; i < 4; i++) {
      const fan = report.sceneRoot.getObjectByName('Astral-Impeller-' + i)!;
      expect(fan.position.y).toBeCloseTo(i === 3 ? -0.013 : -0.055, 5);
    }
    const dimensions = new Box3().setFromObject(report.sceneRoot, true).getSize(new Vector3());
    expect(dimensions.toArray().map(v => Math.round(v * 10000))).toEqual([1493, 760, 3576]);
    const rotors = [0, 1, 2, 3].map(i => report.sceneRoot.getObjectByName('Astral-Impeller-' + i) as Mesh);
    expect(rotors[1].geometry).not.toBe(rotors[0].geometry);
    expect(rotors[3].localToWorld(new Vector3(0, -1, 0)).y).toBeGreaterThan(0);
    expect(bytes.byteLength).toBeLessThanOrEqual(1_500_000);
    for (const rotor of rotors) {
      const positions = rotor.geometry.getAttribute('position');
      let radius = 0;
      for (let i = 0; i < positions.count; i++) {
        radius = Math.max(radius, Math.hypot(positions.getX(i), positions.getZ(i)));
      }
      expect(radius * 1000).toBeLessThan(52); // Inside the fan ring.
    }
    const ports = report.sceneRoot.getObjectsByProperty('name', 'port_12v2x6');
    expect(ports).toHaveLength(1);
    expect(ports[0].type).toBe('Object3D');
    expect(ports[0].position.toArray().map(v => Math.round(v * 10000))).toEqual([-1426, -66, 1425]);
    expect(card.specs).toMatchObject({ slots: 3.8, tdpW: 575, recommendedPsuW: 1000 });
    expect(report.sceneRoot.getObjectByName('port_pcie8')).toBeUndefined();
  } finally {
    report.dispose();
  }
});
