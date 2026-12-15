import { describe, expect, it } from 'vitest';
import { buildModelingPrompt, type ModelingPromptCategory } from '../../src/engine/modelingPrompts';

const categories: ModelingPromptCategory[] = ['case', 'mobo', 'gpu', 'cooler', 'aio', 'ram', 'psu', 'fan'];

describe('buildModelingPrompt', () => {
  it('encodes Mechanical Datum Contract v2 for every category', () => {
    for (const category of categories) {
      const text = buildModelingPrompt({
        category,
        productName: 'Sample',
        dimensionsMm: [120, 240, 36],
        notes: 'keep the bezel',
      });
      expect(text, category).toContain('mate_primary');
      expect(text, category).toContain('assetSpecVersion: "2.0"');
      expect(text, category).toContain('mountInterface');
      expect(text, category).toContain('SFF_Case_Primary');
      expect(text, category).toContain('SFF_Perf_Mesh');
      expect(text, category).toContain('SFF_Case_Fixed_');
      expect(text, category).toContain('SFF_LED_Fixed_');
      expect(text, category).toContain('SFF_LED_ARGB');
      expect(text, category).toContain('#000000');
      expect(text, category).toContain('0.04');
      expect(text, category).toContain('Apply Scale (1,1,1)');
      expect(text, category).toContain('+Y Up');
      expect(text, category).toContain('+Z Front');
      expect(text, category).toContain('-X Window/Left');
      expect(text, category).toContain('CCW');
      expect(text, category).toContain('1 unit = 1m');
      expect(text, category).toContain('normalize-datum.mjs --audit');
      expect(text, category).toContain('6-DoF');
      expect(text, category).toContain('Sample');
      expect(text, category).toContain('120 × 240 × 36 mm');
      expect(text, category).toContain('keep the bezel');
      expect(text, category).not.toContain('standardMountRotDeg');
    }
  });

  it('names the category sockets, interfaces, and triangle caps', () => {
    expect(buildModelingPrompt({ category: 'case' })).toContain('socket_mobo_itx');
    expect(buildModelingPrompt({ category: 'case' })).toContain('socket_fan_top_1');
    expect(buildModelingPrompt({ category: 'case' })).toContain('rad_support_mm');
    expect(buildModelingPrompt({ category: 'case' })).toContain('case.chassis.v1');
    expect(buildModelingPrompt({ category: 'case' })).toContain('180000');

    expect(buildModelingPrompt({ category: 'mobo' })).toContain('socket_cooler_cpu');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('socket_dimm_1');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('socket_gpu_pcie');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('mobo.atx_family.v1');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('150000');

    const gpu = buildModelingPrompt({ category: 'gpu' });
    expect(gpu).toContain('pcie.x16.v1');
    expect(gpu).toContain('port_12v2x6');
    expect(gpu).toContain('port_pcie8');

    expect(buildModelingPrompt({ category: 'cooler' })).toContain('cooler.cpu.v1');
    expect(buildModelingPrompt({ category: 'aio' })).toContain('port_tube_1');
    expect(buildModelingPrompt({ category: 'aio' })).toContain('port_tube_2');
    expect(buildModelingPrompt({ category: 'aio' })).toContain('rad.240.v1');
    expect(buildModelingPrompt({ category: 'ram' })).toContain('dimm.ddr5.v1');
    expect(buildModelingPrompt({ category: 'fan' })).toContain('fan.120.v1');
    expect(buildModelingPrompt({ category: 'fan_top' })).toContain('socket_fan_top_');
    expect(buildModelingPrompt({ category: 'fan_rear' })).toContain('socket_fan_rear_');

    expect(buildModelingPrompt({ category: 'psu' })).toContain('psu.sfx.v1');
    expect(buildModelingPrompt({ category: 'psu', mountInterface: 'psu.atx.v1' })).toContain('psu.atx.v1');
    expect(buildModelingPrompt({ category: 'psu', mountInterface: 'psu' })).toContain('psu.sfx.v1');
    expect(buildModelingPrompt({ category: 'cooler' })).toContain('90000');
    expect(buildModelingPrompt({ category: 'ram' })).toContain('50000');
  });
});
