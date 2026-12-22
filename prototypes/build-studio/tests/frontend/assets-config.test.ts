import { afterEach, describe, expect, it, vi } from 'vitest';
import { focalLengthToVerticalFovDeg, kelvinToTintRgb } from '../../src/engine/domain/presets';
import { parseInitialStateFromUrl, sanitizeRestoredStudioConfig } from '../../src/utils/studioConfig';
import type { FocalLengthMm } from '../../src/engine/domain/types';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe('Studio settings', () => {
  it('accepts only own preset names and supported finite saved settings', () => {
    for (const preset of ['__proto__', 'constructor', 'toString', 'invalid', 'black-studio', 'warm-desk', 'product-rim']) {
      expect(sanitizeRestoredStudioConfig({
        preset, focalLengthMm: 0, exposure: NaN, colorTempK: Infinity,
      }, 'formd-t1')).toEqual({});
      expect(parseInitialStateFromUrl(`?preset=${preset}`, () => false).config.preset).toBe('white-studio');
    }
    expect(sanitizeRestoredStudioConfig({
      preset: 'dark-gaming', focalLengthMm: 85, exposure: 3,
    }, 'formd-t1')).toEqual({ preset: 'dark-gaming', focalLengthMm: 85, exposure: 1.8 });
  });

  it('clamps optics at the boundaries and gives nonfinite inputs neutral defaults', () => {
    const fov = (mm: number) => focalLengthToVerticalFovDeg(mm as FocalLengthMm);
    expect(fov(0)).toBe(fov(50));
    expect(fov(NaN)).toBe(fov(50));
    expect(fov(1)).toBeCloseTo(90);
    expect(fov(35)).toBeGreaterThan(fov(135));
    expect(kelvinToTintRgb(0)).toEqual(kelvinToTintRgb(3200));
    expect(kelvinToTintRgb(10000)).toEqual(kelvinToTintRgb(7500));
    expect(kelvinToTintRgb(NaN)).toEqual([1, 1, 1]);
  });
});

describe('asset URLs', () => {
  it('routes app, model and Basis paths independently and preserves queries', async () => {
    vi.stubEnv('BASE_URL', '/build-studio/');
    vi.stubEnv('VITE_MODEL_BASE_URL', 'https://cdn.example/releases/v1/');
    const { assetUrl } = await import('../../src/engine/core/assetUrl');
    expect(assetUrl('api/studio/asset-by-page?title=FormD%20T1')).toBe('/build-studio/api/studio/asset-by-page?title=FormD%20T1');
    expect(assetUrl('/models/T1.glb')).toBe('https://cdn.example/releases/v1/models/T1.glb');
    expect(assetUrl('/basis/')).toBe('https://cdn.example/releases/v1/basis/');
    expect(assetUrl('https://cdn.example/a.glb')).toBe('https://cdn.example/a.glb');
    expect(assetUrl('https://models.sffwiki.org/a.glb')).toBe('https://models.sffwiki.org/a.glb');
    expect(assetUrl('http://127.0.0.1:5178/a.glb')).toBe('http://127.0.0.1:5178/a.glb');
  });

  it('rejects schemes, ambiguous authorities, traversal and controls', async () => {
    const { assetUrl } = await import('../../src/engine/core/assetUrl');
    for (const url of [
      'javascript:alert(1)', 'data:image/png;base64,AA', '//evil.example/a',
      'https://evil.example/a', 'https://models.sffwiki.org.evil.example/a',
      'https://sffwiki.org@evil.example/a', 'http://sffwiki.org/a',
      '/%2fexample/a', '/models/../a', '/models/%2e%2e/a', '/models/%252e%252e/a',
      'https://sffwiki.org/models/../a', '/models/\ta', '/models/%0aa', '/models\\a',
    ]) expect(() => assetUrl(url), url).toThrow();
  });
});
