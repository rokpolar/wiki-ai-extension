import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import {
  applyCaseFinish, createCustomFinishFromBase, CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS,
  resolveEffectiveCaseFinish, type CaseMaterialEntry,
} from '../../src/engine/rendering/caseMaterials';
import { resolveCaseFinish } from '../../src/engine/domain/caseRegistry';
import { parseInitialStateFromUrl, sanitizeCustomCaseFinish, sanitizeRestoredStudioConfig, serializeCustomFinishParam } from '../../src/utils/studioConfig';
import type { CustomCaseFinish } from '../../src/engine/domain/types';

const base = resolveCaseFinish('lp-p8', resolveCaseFinish('lp-p8', 'obsidian').id);
const custom: CustomCaseFinish = {
  enabled: true, primaryHex: '#112233', secondaryHex: '#445566', railHex: '#778899',
  metalness: 0.6, roughness: 0.3, texturePreset: 'anodized',
};

function entry(name: string, role: CaseMaterialEntry['role']): CaseMaterialEntry {
  const material = new THREE.MeshStandardMaterial({ color: '#abcdef', metalness: 0.5, roughness: 0.5 });
  return {
    material, role, bucket: 'outer', origTransparent: false, origOpacity: 1, origDepthWrite: true, origSinglePass: false,
    source: { name, role, perf: false },
  };
}

describe('resolveEffectiveCaseFinish', () => {
  it('returns base when disabled or missing', () => {
    expect(resolveEffectiveCaseFinish(base)).toBe(base);
    expect(resolveEffectiveCaseFinish(base, { ...custom, enabled: false })).toBe(base);
  });

  it('applies custom colors and keeps the base id', () => {
    const out = resolveEffectiveCaseFinish(base, custom);
    expect(out).toMatchObject({ id: base.id, albedoHex: '#112233', secondaryHex: '#445566', railHex: '#778899',
      swatchHex: '#112233', label: '커스텀 도색', metalness: 0.6, roughness: 0.3 });
  });

  it('clamps metalness and roughness', () => {
    expect(resolveEffectiveCaseFinish(base, { ...custom, metalness: 3, roughness: -1 })).toMatchObject({ metalness: 1, roughness: 0.05 });
    expect(resolveEffectiveCaseFinish(base, { ...custom, metalness: -3, roughness: 9 })).toMatchObject({ metalness: 0, roughness: 0.95 });
  });

  it('preserves Fractal North -mesh suffix logic', () => {
    const mesh = { ...base, id: 'snow-mesh' as typeof base.id };
    const eff = resolveEffectiveCaseFinish(mesh, custom);
    expect(eff.id.endsWith('-mesh')).toBe(true);
    const north = entry('SFF_North_Side', 'other');
    const glass = entry('SFF_Glass_North_Tint', 'glass');
    north.material.visible = false;
    applyCaseFinish([north, glass], eff);
    expect(north.material.visible).toBe(true);
    expect(glass.material.visible).toBe(false);
  });

  it('does not repaint fixed parts or glass', () => {
    const fixed = entry('SFF_Case_Fixed_Walnut', 'fixed');
    const glass = entry('Tempered glass', 'glass');
    const alu = entry('SFF_Case_Primary', 'alu');
    applyCaseFinish([fixed, glass, alu], resolveEffectiveCaseFinish(base, custom));
    const hex = (e: CaseMaterialEntry) => (e.material as THREE.MeshStandardMaterial).color.getHexString();
    expect(hex(fixed)).toBe('abcdef');
    expect(hex(glass)).toBe('abcdef');
    expect(hex(alu)).toBe('112233');
    expect((alu.material as THREE.MeshStandardMaterial).metalness).toBeCloseTo(0.6);
  });
});

describe('presets', () => {
  it('exposes 5 textures and 8 swatches', () => {
    expect(CUSTOM_TEXTURE_PRESETS).toHaveLength(5);
    expect(CUSTOM_COLOR_SWATCHES).toHaveLength(8);
    for (const s of CUSTOM_COLOR_SWATCHES) for (const h of [s.primaryHex, s.secondaryHex, s.railHex]) expect(h).toMatch(/^#[0-9a-f]{6}$/);
  });
  it('createCustomFinishFromBase copies the base', () => {
    const c = createCustomFinishFromBase(base);
    expect(c).toMatchObject({ enabled: false, primaryHex: base.albedoHex, railHex: base.railHex });
    expect(createCustomFinishFromBase(base, true).enabled).toBe(true);
  });
});

describe('sanitizeCustomCaseFinish', () => {
  it('accepts valid input and clamps', () => {
    expect(sanitizeCustomCaseFinish({ ...custom, primaryHex: '#ABCDEF', metalness: 2, roughness: 0 }))
      .toMatchObject({ primaryHex: '#abcdef', metalness: 1, roughness: 0.05, texturePreset: 'anodized', enabled: true });
  });
  it('rejects bad hexes, non-numbers and objects', () => {
    expect(sanitizeCustomCaseFinish({ ...custom, railHex: 'red' })).toBeUndefined();
    expect(sanitizeCustomCaseFinish({ ...custom, metalness: 'x' })).toBeUndefined();
    expect(sanitizeCustomCaseFinish(null)).toBeUndefined();
  });
  it('drops unknown texture presets', () => {
    expect(sanitizeCustomCaseFinish({ ...custom, texturePreset: 'lava' })?.texturePreset).toBeUndefined();
  });
  it('is restored by sanitizeRestoredStudioConfig', () => {
    expect(sanitizeRestoredStudioConfig({ customFinish: custom }, 'lp-p8').customFinish).toMatchObject({ primaryHex: '#112233' });
    expect(sanitizeRestoredStudioConfig({ customFinish: { bad: 1 } }, 'lp-p8').customFinish).toBeUndefined();
  });
});

describe('?paint= URL param', () => {
  it('round-trips', () => {
    const param = serializeCustomFinishParam(custom)!;
    expect(param).toBe('112233,445566,778899,0.6,0.3,anodized');
    const { config } = parseInitialStateFromUrl(`?paint=${param}`, () => false);
    expect(config.customFinish).toEqual(custom);
  });
  it('omits preset and returns null when disabled', () => {
    expect(serializeCustomFinishParam({ ...custom, texturePreset: undefined })).toBe('112233,445566,778899,0.6,0.3');
    expect(serializeCustomFinishParam({ ...custom, enabled: false })).toBeNull();
    expect(serializeCustomFinishParam()).toBeNull();
  });
  it('ignores malformed values and stays backward compatible', () => {
    expect(parseInitialStateFromUrl('?paint=zzz', () => false).config.customFinish).toBeUndefined();
    expect(parseInitialStateFromUrl('?paint=112233,445566', () => false).config.customFinish).toBeUndefined();
    expect(parseInitialStateFromUrl('?case=lp-p8', () => false).config.customFinish).toBeUndefined();
  });
});
