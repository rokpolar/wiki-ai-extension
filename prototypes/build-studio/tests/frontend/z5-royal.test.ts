import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import { validateGlbBuffer } from '../../src/engine/domain/glbValidator';

it('validates the silver Royal kit and its optical materials', async () => {
  const part = seed.parts.find(p => p.id === 'trident-z5-royal-silver')!;
  const path = 'public' + part.glbUrl;
  const report = await validateGlbBuffer(new Uint8Array(readFileSync(path)).buffer, path, 'ram', {
    heightMm: part.specs.heightMm, depthMm: part.specs.lengthMm,
  });
  try {
    expect(report.verdict, JSON.stringify(report.checks)).toBe('pass');
    const names = new Set<string>();
    report.sceneRoot.traverse(o => {
      if (!('material' in o)) return;
      const m = o.material as { name: string; metalness: number; roughness: number };
      names.add(m.name);
      if (m.name.startsWith('SFF_Alu_Anodized_Mirror_')) {
        expect(m.metalness).toBe(1);
        expect(m.roughness).toBeCloseTo(0.04, 4);
      }
    });
    expect(names.has('SFF_Alu_Anodized_Mirror_RoyalSilver')).toBe(true);
    expect(names.has('SFF_Alu_Anodized_Mirror_Polished')).toBe(true);
    expect(names.has('SFF_Glass_Smoke')).toBe(true);
    expect(names.has('SFF_LED_ARGB')).toBe(true);
  } finally {
    report.dispose();
  }
});
