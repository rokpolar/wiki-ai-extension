import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { loadModel } from './datum-scene';
import {
  applyCaseFinish, createCustomFinishFromBase, CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS,
  hasTwoToneZones, prepareCaseMaterials, reclassifyCaseMaterials, resolveEffectiveCaseFinish, supportsTwoTonePaint, swapCustomFinishZones, TWO_TONE_SWATCHES,
  type CaseMaterialEntry,
} from '../../src/engine/rendering/caseMaterials';
import { getCaseDefinition, getCaseFinishes, resolveCaseFinish } from '../../src/engine/domain/caseRegistry';
import { parseInitialStateFromUrl, sanitizeCustomCaseFinish, sanitizeRestoredStudioConfig, serializeCustomFinishParam } from '../../src/utils/studioConfig';
import type { CaseId, CustomCaseFinish } from '../../src/engine/domain/types';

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

const twoTone: CustomCaseFinish = {
  ...custom, twoToneEnabled: true, secondaryTexturePreset: 'powder-coat', secondaryMetalness: 0.12, secondaryRoughness: 0.58,
};
const parsePaint = (value: string) =>
  parseInitialStateFromUrl(`?paint=${encodeURIComponent(value)}`, () => false).config.customFinish;

describe('two-tone detection', () => {
  it('follows official two-tone finishes', () => {
    expect(supportsTwoTonePaint(getCaseFinishes('formd-t1'))).toBe(true);
    expect(supportsTwoTonePaint(getCaseFinishes('hyte-x50'))).toBe(false);
  });

  it('needs separate outer primary and secondary zones', () => {
    const alu = entry('SFF_Case_Primary', 'alu');
    const carbon = entry('SFF_Case_Secondary', 'carbon');
    expect(hasTwoToneZones([alu, carbon])).toBe(true);
    expect(supportsTwoTonePaint([], [alu, carbon])).toBe(true);
    expect(hasTwoToneZones([entry('Frost • anodized', 'frost'), carbon])).toBe(true);
    expect(hasTwoToneZones([alu])).toBe(false);
    expect(hasTwoToneZones([alu, { ...carbon, bucket: 'chassis' }])).toBe(false);
    expect(hasTwoToneZones([alu, { ...carbon, role: 'fixed' }])).toBe(false);
  });
});

describe('paint zones of the real case models', () => {
  const load = async (caseId: CaseId) => {
    const def = getCaseDefinition(caseId);
    const model = await loadModel(def.glbUrl);
    const nodes = model.children.map((object) => ({ object, partGroup: Number(object.userData.part ?? 0) }));
    const grain = { roughnessMap: new THREE.Texture(), bumpMap: new THREE.Texture() } as never;
    const perforation = { alphaMap: null, normalMap: null, roughnessMap: null } as never;
    const { entries } = prepareCaseMaterials(nodes, caseId, () => perforation, new Set());
    reclassifyCaseMaterials(entries, def.fixedParts ?? [], grain);
    return entries;
  };
  const look = ({ material }: CaseMaterialEntry) => {
    const { color, metalness, roughness } = material as THREE.MeshStandardMaterial;
    return { color: `#${color.getHexString()}`, metalness, roughness };
  };

  it.each<[CaseId, boolean]>([
    ['formd-t1', true], ['ncase-m2-round', true], ['dan-a4-h2o', true],
    ['fractal-design-ridge', true], ['fractal-design-mood', true], ['lp-p8', false],
  ])('%s has two paintable zones: %s', async (caseId, expected) => {
    expect(hasTwoToneZones(await load(caseId))).toBe(expected);
  });

  it.each<[CaseId, string]>([
    ['fractal-design-ridge', 'SFF_Ridge_Textile'], ['fractal-design-mood', 'SFF_Mood_Textile'],
  ])('%s fabric takes combos and swaps but stays fabric', async (caseId, name) => {
    const entries = await load(caseId);
    const fabric = entries.find((e) => e.source.name === name)!;
    const shell = entries.find((e) => e.source.name === 'SFF_Case_Primary')!;
    const authored = look(fabric);
    const finish = resolveCaseFinish(caseId, getCaseDefinition(caseId).defaultFinish);
    applyCaseFinish(entries, resolveEffectiveCaseFinish(finish, twoTone));
    expect(look(shell)).toEqual({ color: '#112233', metalness: 0.6, roughness: 0.3 });
    expect(look(fabric)).toEqual({ ...authored, color: '#445566' });
    applyCaseFinish(entries, resolveEffectiveCaseFinish(finish, swapCustomFinishZones(twoTone)));
    expect(look(shell)).toEqual({ color: '#445566', metalness: 0.12, roughness: 0.58 });
    expect(look(fabric)).toEqual({ ...authored, color: '#112233' });
    expect(authored.metalness).toBe(0);
  });
});

describe('two-tone finish', () => {
  const surface = (e: CaseMaterialEntry) => {
    const { metalness, roughness } = e.material as THREE.MeshStandardMaterial;
    return { metalness, roughness };
  };

  it('gives the secondary zone its own surface only when enabled', () => {
    const alu = entry('SFF_Case_Primary', 'alu');
    const carbon = entry('SFF_Case_Secondary', 'carbon');
    applyCaseFinish([alu, carbon], resolveEffectiveCaseFinish(base, twoTone));
    expect(surface(alu)).toEqual({ metalness: 0.6, roughness: 0.3 });
    expect(surface(carbon)).toEqual({ metalness: 0.12, roughness: 0.58 });
    applyCaseFinish([alu, carbon], resolveEffectiveCaseFinish(base, { ...twoTone, twoToneEnabled: false }));
    expect(surface(carbon)).toEqual({ metalness: 0.6, roughness: 0.3 });
  });

  it('caps perforated secondary metalness and falls back to the primary surface', () => {
    const mesh = entry('SFF_Perf_Mesh', 'carbon');
    mesh.source.perf = true;
    applyCaseFinish([mesh], resolveEffectiveCaseFinish(base, { ...twoTone, secondaryMetalness: 0.95 }));
    expect(surface(mesh).metalness).toBe(0.7);
    const finish = resolveEffectiveCaseFinish(base, { ...custom, twoToneEnabled: true });
    expect(finish).toMatchObject({ secondaryMetalness: 0.6, secondaryRoughness: 0.3 });
  });

  it('swaps colors, and surfaces only when they differ per zone', () => {
    expect(swapCustomFinishZones(custom)).toEqual({ ...custom, primaryHex: '#445566', secondaryHex: '#112233' });
    const swapped = swapCustomFinishZones(twoTone);
    expect(swapped).toMatchObject({
      primaryHex: '#445566', metalness: 0.12, roughness: 0.58, texturePreset: 'powder-coat',
      secondaryHex: '#112233', secondaryMetalness: 0.6, secondaryRoughness: 0.3, secondaryTexturePreset: 'anodized',
    });
    expect(swapCustomFinishZones(swapped)).toEqual(twoTone);
  });

  it('ships valid curated combos', () => {
    const textures = CUSTOM_TEXTURE_PRESETS.map((p) => p.id);
    expect(new Set(TWO_TONE_SWATCHES.map((s) => s.id)).size).toBe(TWO_TONE_SWATCHES.length);
    for (const s of TWO_TONE_SWATCHES) {
      for (const hex of [s.primaryHex, s.secondaryHex, s.railHex]) expect(hex).toMatch(/^#[0-9a-f]{6}$/);
      expect(textures).toContain(s.texturePreset);
      expect(textures).toContain(s.secondaryTexturePreset);
    }
  });
});

describe('two-tone ?paint= and ?build= persistence', () => {
  it('round-trips with and without presets', () => {
    const param = serializeCustomFinishParam(twoTone)!;
    expect(param).toBe('112233,445566,778899,0.6,0.3,anodized,2t,0.12,0.58,powder-coat');
    expect(parsePaint(param)).toEqual(twoTone);
    const { texturePreset: _a, secondaryTexturePreset: _b, ...bare } = twoTone;
    expect(serializeCustomFinishParam(bare)).toBe('112233,445566,778899,0.6,0.3,,2t,0.12,0.58');
    expect(parsePaint(serializeCustomFinishParam(bare)!)).toEqual(bare);
  });

  it('keeps existing links identical and ignores unknown suffixes', () => {
    expect(serializeCustomFinishParam({ ...twoTone, twoToneEnabled: false })).toBe(serializeCustomFinishParam(custom));
    expect(parsePaint('112233,445566,778899,0.6,0.3,anodized')).toEqual(custom);
    expect(parsePaint('112233,445566,778899,0.6,0.3,anodized,zz,1,1')).toEqual(custom);
  });

  it('survives malformed secondary values', () => {
    const parsed = parsePaint('112233,445566,778899,0.6,0.3,anodized,2t,abc,,lava')!;
    expect(parsed).toEqual({ ...custom, twoToneEnabled: true });
  });

  it('restores saved builds and clamps', () => {
    const restored = sanitizeRestoredStudioConfig(JSON.parse(JSON.stringify({ customFinish: twoTone })), 'formd-t1');
    expect(restored.customFinish).toEqual(twoTone);
    expect(sanitizeCustomCaseFinish({ ...twoTone, secondaryMetalness: 4, secondaryRoughness: 0 }))
      .toEqual({ ...twoTone, secondaryMetalness: 1, secondaryRoughness: 0.05 });
    // A secondary surface without the option being on is stale: links drop it, and so do saved builds.
    for (const twoToneEnabled of [false, 'yes', undefined]) {
      expect(sanitizeCustomCaseFinish({ ...twoTone, twoToneEnabled })).toEqual(custom);
    }
  });
});
