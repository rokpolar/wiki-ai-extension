import { describe, expect, it } from 'vitest';
import {
  buildGptPluginPrompt, buildModelingPrompt, REFERENCE_SLOT, type ModelingPromptCategory,
} from '../../src/engine/domain/modelingPrompts';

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
      expect(text, category).not.toContain('normalize-datum');
      expect(text, category).toContain('[역할 및 워크플로우]');
      expect(text, category).toContain('blender -b --factory-startup --python build.py');
      expect(text, category).toContain('[금지 사항]');
      expect(text, category).toContain('[build.py 내 자체 검증 및 시각 검수]');
      expect(text, category).toContain('±5mm');
      expect(text, category.trimEnd()).toContain('신규 3D 모델 제작');
      expect(text.trimEnd().endsWith(REFERENCE_SLOT), category).toBe(true);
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

  it('switches to the update workflow and keeps the datum contract', () => {
    const text = buildModelingPrompt({
      category: 'gpu', wikiTitle: 'NVIDIA GeForce RTX 5090 Founders Edition', mode: 'update',
      dimensionsMm: [137, 304, 40], existingModelNote: '현재 GLB: /models/RTX5090FE.glb',
    });
    expect(text).toContain('기존 3D 모델 수정 (교체 제출');
    expect(text).toContain('원점');
    expect(text).toContain('socket_* / port_* 위치와 extras는 그대로 유지');
    expect(text).toContain('기존 .glb 파일');
    expect(text).toContain('/models/RTX5090FE.glb');
    expect(text).toContain('SFFWiki 문서명: NVIDIA GeForce RTX 5090 Founders Edition');
    expect(text).not.toContain('신규 3D 모델 제작');
  });

  it('builds a short GPT plugin request that respects publish rights', () => {
    const approved = buildGptPluginPrompt({ category: 'cooler', wikiTitle: 'Noctua NH-L9a', dimensionsMm: [95, 95, 37] });
    expect(approved).toContain('"Noctua NH-L9a"');
    expect(approved).toContain('generate_3d_model(publish=false)');
    expect(approved).toContain('submission_type="new", publish=true');
    expect(approved).toContain('cooler.cpu.v1');
    expect(approved).toContain('95 × 95 × 37 mm');
    const pending = buildGptPluginPrompt({ category: 'gpu', wikiTitle: 'X', mode: 'update', canPublish: false });
    expect(pending).toContain('submission_type="update", publish=false');
    expect(pending).toContain('renderJobId');
  });
});
