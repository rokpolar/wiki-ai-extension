import { describe, expect, it } from 'vitest';
import {
  buildGptPluginPrompt, buildModelingPrompt, REFERENCE_SLOT, type ModelingPromptCategory,
} from '../../src/engine/domain/modelingPrompts';

const categories: ModelingPromptCategory[] = ['case', 'mobo', 'gpu', 'cooler', 'aio', 'aio_rad', 'ram', 'psu', 'fan'];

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
    expect(buildModelingPrompt({ category: 'case' })).toContain('500000');

    expect(buildModelingPrompt({ category: 'mobo' })).toContain('socket_cooler_cpu');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('socket_dimm_1');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('socket_gpu_pcie');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('mobo.atx_family.v1');
    expect(buildModelingPrompt({ category: 'mobo' })).toContain('300000');

    const gpu = buildModelingPrompt({ category: 'gpu' });
    expect(gpu).toContain('pcie.x16.v1');
    expect(gpu).toContain('port_12v2x6');
    expect(gpu).toContain('port_pcie8');

    expect(buildModelingPrompt({ category: 'cooler' })).toContain('cooler.cpu.v1');
    expect(buildModelingPrompt({ category: 'aio' })).toContain('port_tube_1');
    expect(buildModelingPrompt({ category: 'aio' })).toContain('port_tube_2');
    expect(buildModelingPrompt({ category: 'aio' })).toContain('rad.240.v1');
    const radiator = buildModelingPrompt({ category: 'aio_rad', mode: 'update' });
    for (const term of ['port_rad_1', 'port_rad_2', 'mountInterface: "rad.240.v1"', 'rad.360.v1', 'radiatorGlbUrl',
      '--category aio_rad', 'pull <part_id> --radiator', '튜브와 워터블록/펌프를 넣지 않는다']) {
      expect(radiator).toContain(term);
    }
    expect(radiator).not.toContain('AIO는 워터블록/펌프만');
    expect(buildModelingPrompt({ category: 'ram' })).toContain('dimm.ddr5.v1');
    expect(buildModelingPrompt({ category: 'fan' })).toContain('fan.120.v1');
    expect(buildModelingPrompt({ category: 'fan_top' })).toContain('socket_fan_top_');
    expect(buildModelingPrompt({ category: 'fan_rear' })).toContain('socket_fan_rear_');

    expect(buildModelingPrompt({ category: 'psu' })).toContain('psu.sfx.v1');
    expect(buildModelingPrompt({ category: 'psu', mountInterface: 'psu.atx.v1' })).toContain('psu.atx.v1');
    expect(buildModelingPrompt({ category: 'psu', mountInterface: 'psu' })).toContain('psu.sfx.v1');
    expect(buildModelingPrompt({ category: 'cooler' })).toContain('200000');
    expect(buildModelingPrompt({ category: 'ram' })).toContain('120000');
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
    expect(approved).toContain('generate_3d_model(page_title="Noctua NH-L9a", category="cooler", shapes=[...], publish=false)');
    expect(approved).toContain('submission_type="new", publish=true');
    expect(approved).toContain('cooler.cpu.v1');
    expect(approved).toContain('95 × 95 × 37 mm');
    const update = buildGptPluginPrompt({ category: 'gpu', wikiTitle: 'X', mode: 'update' });
    expect(update).toContain('submission_type="update", publish=true');
    expect(update).toContain('renderJobId');
  });

  it.each(['new', 'update'] as const)('walks the agent through validate → self-fix → draft preview (%s)', (mode) => {
    const text = buildModelingPrompt({ category: 'gpu', wikiTitle: 'RTX 5090 FE', mode });
    const order = ['[검수]', '[제출]', '경로 A', 'create_model_upload_session(title="RTX 5090 FE", category="gpu")',
      'POST /api/studio/validate', 'POST /api/studio/submissions', '경로 B', 'SFFWIKI_TOKEN 환경변수',
      'sffwiki_studio_cli.py validate', 'sffwiki_studio_cli.py push', '경로 C', '3D 모델 올리기', REFERENCE_SLOT];
    let last = -1;
    for (const marker of order) {
      const at = text.indexOf(marker, last + 1);
      expect(at, marker).toBeGreaterThan(last);
      last = at;
    }
    expect(text).toContain('eligible: true가 될 때까지 반복');
    expect(text).toContain('validation.checks');
    expect(text).toContain(`submissionType=${mode}, draft=true`);
    expect(text).toContain('?preview=<id>');
    expect(text).toContain("validate model.glb --category gpu --title 'RTX 5090 FE' --json");
    expect(text).toContain(`push model.glb --category gpu --title 'RTX 5090 FE' --${mode} --draft --json`);
    expect(text).toContain('종료 코드 0 = 통과, 2 = 검수 실패');
    expect(text).toContain('Authorization: Bearer $SFFWIKI_TOKEN');
    expect(text).toMatch(/sff_pat_\.\.\. \/ sff_upl_\.\.\.\)은 .*절대 출력하거나 저장하지 않는다/);
    expect(text).toContain('get_3d_model_info(title="RTX 5090 FE", category="gpu")');
    expect(text).toContain('[설명서·도면 부재 시 장착 위치 결정 규칙]');
    expect(text.includes('pull <part_id> -o existing.glb')).toBe(mode === 'update');
  });

  it.each(['new', 'update'] as const)('keeps CLI commands copy-pasteable (%s)', (mode) => {
    const text = buildModelingPrompt({ category: 'gpu', wikiTitle: 'RTX 5090 FE', mode });
    const commands = [...text.matchAll(/`(python3 [^`]*)`/g)].map(match => match[1]);
    const cli = 'python3 prototypes/build-studio/scripts/cli/sffwiki_studio_cli.py';
    const target = "--category gpu --title 'RTX 5090 FE'";
    expect(commands).toEqual([
      ...(mode === 'update'
        ? [`${cli} info --by-title 'RTX 5090 FE' --json`, `${cli} pull <part_id> -o existing.glb`]
        : []),
      `${cli} validate model.glb ${target} --json`,
      `${cli} push model.glb ${target} --${mode} --draft --json`,
    ]);
    for (const command of commands) expect(command).not.toMatch(/[ㄱ-ㅎㅏ-ㅣ가-힣]/);
    // No command may appear outside a code span.
    expect(text.replace(/`[^`]*`/g, '')).not.toContain('sffwiki_studio_cli.py');
  });

  it('emits API categories and shell-safe titles in the submission commands', () => {
    const fan = buildModelingPrompt({ category: 'fan', wikiTitle: "Bob's $(fan)" });
    expect(fan).toContain(String.raw`--category fan_top --title 'Bob'\''s $(fan)'`);
    expect(fan).not.toContain('--category fan ');
    expect(buildModelingPrompt({ category: 'fan_rear' })).toContain("--category fan_rear --title '<SFFWiki 문서명>'");
  });

  it('offers the GPT plugin a local Blender draft path next to server rendering', () => {
    for (const mode of ['new', 'update'] as const) {
      const text = buildGptPluginPrompt({ category: 'fan', wikiTitle: 'X', mode });
      expect(text).toContain('카테고리: fan_top /');
      expect(text).toContain('create_model_upload_session(title="X", category="fan_top")');
      expect(text).toContain('eligible: true');
      expect(text).toContain('draft=true');
      expect(text).toContain('previewUrl');
      expect(text).toContain('generate_3d_model(page_title="X", category="fan_top", shapes=[...], publish=false)');
      expect(text).toContain(
        `register_3d_model(page_title="X", category="fan_top", job_id=..., submission_type="${mode}", publish=true)`);
      expect(text).toContain('get_3d_model_info(title="X", category="fan_top")');
    }
  });

  it.each(['new', 'update'] as const)('sends pending accounts to web upload instead of MCP tools (%s)', (mode) => {
    const text = buildGptPluginPrompt({ category: 'fan', wikiTitle: 'X', mode, canPublish: false });
    expect(text).not.toMatch(/generate_3d_model|register_3d_model|create_model_upload_session|get_3d_model_info/);
    expect(text).toContain('승인된 SFFWiki 회원 전용');
    expect(text).toContain('/build-studio/?mode=submit');
    expect(text).toContain('검수 대기열');
    expect(text).toContain('표준 모델링 프롬프트');
    expect(text).toContain('DCinside upza 갤러리');
    expect(text).toContain('카테고리: fan_top /');
  });

  it.each(['new', 'update'] as const)('sends logged-out users to anonymous web upload (%s)', (mode) => {
    const text = buildGptPluginPrompt({ category: 'gpu', wikiTitle: 'X', mode, canPublish: false, accountState: 'logged_out' });
    expect(text).not.toMatch(/generate_3d_model|register_3d_model|create_model_upload_session|get_3d_model_info/);
    expect(text).not.toContain('가입 승인 대기 중');
    expect(text).toContain('아직 SFFWiki에 로그인하지 않은 상태야.');
    expect(text).toContain('SFFWiki MCP 3D 도구는 승인된 회원 전용이므로 MCP 3D 도구를 호출하지 마.');
    expect(text).toContain('표준 모델링 프롬프트');
    expect(text).toContain('로그인 없이 Build Studio 웹(https://sffwiki.org/build-studio/?mode=submit)');
    expect(text).toContain('검수 대기열');
    expect(text).toContain('SFFWiki에 로그인하고');
    expect(text.includes('기존 모델의 원점, 소켓 규약을 유지')).toBe(mode === 'update');
    // accountState alone is enough to withhold the MCP tools.
    expect(buildGptPluginPrompt({ category: 'gpu', wikiTitle: 'X', accountState: 'logged_out' })).toBe(
      buildGptPluginPrompt({ category: 'gpu', wikiTitle: 'X', canPublish: false, accountState: 'logged_out' }));
  });
});
