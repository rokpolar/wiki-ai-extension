import rules from '../../../backend/data/asset_compat_rules.json';
import type { SandboxAssetCategory } from './glbValidator';

/**
 * Copy-ready Mechanical Datum Contract v2 prompts. `buildModelingPrompt` is pasted into the
 * user's own Codex / AI coding agent together with photos, links and specs; the agent writes a
 * self-contained Blender build.py, exports the .glb, then validates it and uploads a private draft
 * (SFFWiki MCP, API token, or manual upload). `buildGptPluginPrompt` is the short request for any
 * SFFWiki MCP client (ChatGPT, Claude, Codex, Cursor, etc.). Wording follows asset_compat_rules.json; both prompts are Korean-only.
 */

export type ModelingMode = 'new' | 'update';

export type ModelingPromptCategory = SandboxAssetCategory | 'fan';

export interface ModelingPromptDimensions {
  width?: number;
  depth?: number;
  height?: number;
}

export interface ModelingPromptInput {
  category: ModelingPromptCategory;
  productName?: string;
  /** Millimetres. Object fields are W / D / H, or a `[W, D, H]` tuple. */
  dimensionsMm?: ModelingPromptDimensions | readonly number[];
  /** v2 interface string (`cooler.cpu.v1`) or a short alias (`cooler`, `psu`, `fan_top`). */
  mountInterface?: string;
  notes?: string;
  /** SFFWiki page title (defaults to productName). */
  wikiTitle?: string;
  /** new = first model for the product, update = improve/replace the registered model. */
  mode?: ModelingMode;
  /** Optional context about the current model (e.g. its GLB URL or what to improve). */
  existingModelNote?: string;
}

const INTERFACE_ALIASES: Record<string, string> = {
  case: rules.mountInterfaces.case,
  mobo: rules.mountInterfaces.mobo,
  gpu: rules.mountInterfaces.gpu,
  cooler: rules.mountInterfaces.cooler,
  aio: rules.mountInterfaces.cooler,
  aio_rad: rules.mountInterfaces.rad,
  ram: rules.mountInterfaces.ram,
  psu: rules.mountInterfaces.psuSfx,
  fan: rules.mountInterfaces.fan,
  fan_top: rules.mountInterfaces.fan,
  fan_rear: rules.mountInterfaces.fan,
};

type RuleId = keyof typeof rules.categories;

function ruleCategory(category: ModelingPromptCategory): RuleId {
  if (category === 'fan') return 'fan_top';
  return category;
}

function positive(value: number | undefined): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : undefined;
}

function readDims(input: ModelingPromptInput['dimensionsMm']): ModelingPromptDimensions {
  if (!input) return {};
  if (Array.isArray(input)) {
    return { width: positive(input[0]), depth: positive(input[1]), height: positive(input[2]) };
  }
  const dims = input as ModelingPromptDimensions;
  return {
    width: positive(dims.width),
    depth: positive(dims.depth),
    height: positive(dims.height),
  };
}

function resolveInterface(category: RuleId, override?: string): string {
  const rule = rules.categories[category];
  const fallback = 'mountInterface' in rule && rule.mountInterface
    ? rule.mountInterface
    : 'mountInterfaces' in rule
      ? rule.mountInterfaces[0]
      : '';
  if (!override?.trim()) return fallback;
  const token = override.trim();
  if (token.includes('.')) return token;
  return INTERFACE_ALIASES[token] ?? token;
}

function dimensionLine(dims: ModelingPromptDimensions): string {
  const w = dims.width ? String(dims.width) : 'W';
  const d = dims.depth ? String(dims.depth) : 'D';
  const h = dims.height ? String(dims.height) : 'H';
  if (!dims.width && !dims.depth && !dims.height) return '실측 기입 (예: 170 × 330 × 262 mm)';
  return `${w} × ${d} × ${h} mm`;
}

function categoryNarrative(category: ModelingPromptCategory, iface: string): string {
  const fan = rules.socketFanExtrasSchema;
  switch (category) {
    case 'case':
      return [
        '원점 mate_primary = 발바닥 접지면 중심. min Y = 0.',
        '전면 +Z, 창/좌측 -X, 후면 -Z.',
        `필수 6-DoF 메인보드 소켓 (1개 이상): ITX 를 지원하면 socket_mobo_itx (mountInterface "${rules.mountInterfaces.mobo}"), mATX·ATX 전용이면 socket_mobo_matx ("mobo.matx.v1") / socket_mobo_atx ("mobo.atx.v1").`,
        `필수 6-DoF GPU 소켓 (1개 이상): 실물 GPU 장착 위치마다 슬롯 위치(PCIe 골드핑거 기준점)와 장착 방향(회전)만 socket_gpu_* (mountInterface "${rules.mountInterfaces.gpu}", 선택 label)로 둔다. GPU 로컬 축은 브래킷 -Z, 길이 +Z, 높이 -X, 두께 -Y, 백플레이트 +Y. 장착 위치가 2곳 이상이면 socket_gpu_pcie 외에 socket_gpu_vertical / socket_gpu_2 등을 모두 둔다.`,
        `선택 소켓: socket_psu_sfx, socket_psu_atx, socket_rad_top 및 실물 모든 팬 장착 위치의 socket_fan_<zone>_<n> (${fan.zones.join(' | ')}, 예: socket_fan_top_1, socket_fan_front_1, socket_fan_rear_1, socket_fan_bottom_1, socket_fan_side_1, 로컬 +Y는 케이스 안쪽, mountInterface "fan.<size>.v1").`,
        `팬 소켓 선택 extras: 다중 규격 지원 시 sizes_mm (${fan.sizesMm.join(', ')})만 적으면 엔진이 호환 규격을 자동 인식한다. 필요 시 default_dir (${fan.defaultDirs.join(' | ')}), max_thickness_mm, rad_support_mm (${fan.radSupportMm.join(' | ')}) 추가.`,
        '모든 케이스 메시는 한 그룹에만 포함하고 좌우 측판을 독립 그룹으로 만들고 (일체형 외피만 shell +Y part 4와 rear -Z part 5) extras에 label, 고유 양의 정수 part, panelRole, travelSpace="gltf", travel(mm) 지정.',
        'panelRole은 left(-X), right(+X), front(+Z), rear(-Z), top(+Y), bottom(-Y), fixed(고정), internal(내부) 중 선택.',
        '패널은 지정된 단일 축으로만 1 mm 초과 5000 mm 이하 이동, 같은 part는 같은 역할과 이동값. 양측 패널 열기/닫기와 분해/복귀를 확인한다. 타공은 SFF_Perf_Mesh 2트라이 평면.',
      ].join('\n');
    case 'mobo':
      return [
        '원점 mate_primary = 후면 I/O 스탠드오프 기준점. PCB 밑면 Y = 0.',
        '부품면 +Y, 전면 +X, 확장 +Z. ITX → mATX → ATX 가 같은 원점을 공유한다.',
        `socket_cooler_cpu mountInterface "${rules.mountInterfaces.cooler}".`,
        `socket_dimm_1 (및 선택 socket_dimm_2) mountInterface "${rules.mountInterfaces.ram}".`,
        `socket_gpu_pcie mountInterface "${rules.mountInterfaces.gpu}".`,
        '선택 포트 port_atx24. 소켓은 6-DoF (위치 + 회전)이며 extraTravel 은 보드 로컬 미터이다.',
      ].join('\n');
    case 'gpu':
      return [
        '원점 mate_primary = PCIe x16 골드핑거 삽입 기준점.',
        '브래킷 -Z, 길이 +Z, 카드 높이 -X, 두께 -Y, 백플레이트 +Y.',
        '선택 6-DoF 전원 포트: port_12v2x6 또는 port_pcie8.',
      ].join('\n');
    case 'cooler':
      return [
        '원점 mate_primary = 히트스프레더 접촉면 중심 (Y = 0).',
        '히트싱크 성장 +Y, 송풍 -Z.',
        '필수 Empty 는 mate_primary 뿐이다.',
      ].join('\n');
    case 'aio':
      return [
        '원점 mate_primary = 콜드플레이트 밑면 중심 (Y = 0). 높이 성장 +Y.',
        '워터블록만 모델링한다. 라디에이터, 팬, 튜브는 넣지 않는다 (라디에이터는 같은 문서에 aio_rad로 따로 올린다).',
        '필수 6-DoF 포트 port_tube_1, port_tube_2 (서로 2mm 이상 간격).',
        `선택 port_rad_1, port_rad_2. 라디에이터 mountInterface 는 "${rules.mountInterfaces.rad}".`,
        '펌프 RGB 는 SFF_LED_ARGB 또는 SFF_LED_RGB_* 와 0이 아닌 emissive.',
      ].join('\n');
    case 'aio_rad':
      return [
        '원점 mate_primary = 라디에이터 장착 나사면 중심 (Y = 0). 본체와 팬은 +Y, 길이 방향은 Z.',
        '라디에이터와 팬만 모델링한다. 워터블록과 튜브는 넣지 않는다 (워터블록은 같은 문서에 aio로 따로 올린다).',
        '필수 6-DoF 포트 port_rad_1, port_rad_2 를 호스 피팅 위치에 둔다 (서로 2mm 이상 간격).',
        `라디에이터 크기에 맞는 mountInterface "${iface}". 허용 값: ${rules.categories.aio_rad.mountInterfaces.join(', ')}.`,
      ].join('\n');
    case 'ram':
      return [
        'GLB 는 DDR5 모듈 1개만 담는다. 엔진이 socket_dimm_* 마다 복제한다.',
        '원점 mate_primary = 골드핑거 하단 중심 (Y = 0). 높이 +Y.',
      ].join('\n');
    case 'psu':
      return [
        '원점 mate_primary = AC 인렛 나사면 중심 (Z = 0).',
        '본체 +Z, 상단 +Y, 팬 그릴 -Y.',
        `선택한 mountInterface "${iface}". 허용 값: ${rules.categories.psu.mountInterfaces.join(', ')}.`,
        '선택 6-DoF 포트: port_atx24, port_gpu_pwr.',
      ].join('\n');
    case 'fan':
    case 'fan_top':
    case 'fan_rear':
      return [
        category === 'fan_rear'
          ? '배치 존: fan_rear (후면). 케이스 소켓은 socket_fan_rear_*.'
          : category === 'fan_top'
            ? '배치 존: fan_top (상단). 케이스 소켓은 socket_fan_top_*.'
            : '같은 팬 메시를 fan_top (socket_fan_top_*) 과 fan_rear (socket_fan_rear_*) 에 쓴다.',
        '원점 mate_primary = 장착 나사면 중심 (Y = 0).',
        '본체는 +Y 로 0..27mm. 배기(송풍) 방향은 +Y.',
        '120mm 나사 피치 105mm, 140mm 나사 피치 124.5mm 를 원점 중심에 둔다.',
      ].join('\n');
    default:
      return `원점 mate_primary (0,0,0). mountInterface "${iface}".`;
  }
}

export const REFERENCE_SLOT = '--- [여기에 제품 사진 / 공식 링크 / 참고 자료를 붙여넣으세요] ---';

const STUDIO_ORIGIN = 'https://sffwiki.org';
const STUDIO_URL = `${STUDIO_ORIGIN}/build-studio`;

/** Repo-relative path of the official single-file CLI. */
const STUDIO_CLI = 'python3 prototypes/build-studio/scripts/cli/sffwiki_studio_cli.py';

function shellQuote(value: string): string {
  return `'${value.replace(/'/g, `'\\''`)}'`;
}

function mcpPath(category: RuleId, wikiTitle: string, mode: ModelingMode): string[] {
  const quoted = JSON.stringify(wikiTitle);
  return [
    '경로 A — SFFWiki MCP가 연결된 경우 (권장)',
    ...(mode === 'update'
      ? [`  - 수정 전에 get_3d_model_info(title=${quoted}, category="${category}")로 기존 ${category === 'aio_rad' ? 'radiatorGlbUrl' : 'glbUrl'}, dimensionsMm, mountInterface, requiredNodes, specRules, modelingRules를 조회하고, .glb를 내려받아 그 파일을 기준으로 수정한다.`]
      : [`  - 제작 전에 get_3d_model_info(title=${quoted}, category="${category}")로 해당 카테고리의 specRules(originCheck·필수 노드·예산)와 modelingRules(표준 소켓 회전·설명서 부재 시 폴백 규칙)를 확인한다.`]),
    `  - create_model_upload_session(title=${quoted}, category="${category}")로 15분짜리 단기 토큰(sff_upl_...)과 validateUrl / submitUrl을 발급받는다. 만료되면 다시 발급한다.`,
    '  - validateUrl(POST /api/studio/validate)에 Authorization: Bearer 헤더와 multipart file, category, wikiTitle(응답에 적힌 그대로)을 보내 드라이런 검수하고, eligible: true까지 자동 수정 루프를 돈다.',
    `  - 통과하면 submitUrl(POST /api/studio/submissions)에 같은 필드와 submissionType=${mode}, draft=true를 보내고, 반환된 previewUrl(?preview=<id>)을 사용자에게 전달한다.`,
    '  - MCP가 approval_pending으로 거절하면 승인 대기 계정이므로 경로 C로 진행한다.',
  ];
}

function cliPath(category: RuleId, title: string, mode: ModelingMode): string[] {
  const target = `--category ${category} --title ${title}`;
  return [
    '경로 B — MCP 없이 SFFWIKI_TOKEN 환경변수가 있는 경우',
    '  - CLI 경로는 저장소 루트 기준이다. 파일을 따로 받았다면 그 경로로 바꿔 실행한다.',
    ...(mode === 'update'
      ? [`  - 수정 전에 \`${STUDIO_CLI} info --by-title ${title} --json\`으로 기존 모델의 id, glbUrl, 치수, 필수 노드를 조회하고, \`${STUDIO_CLI} pull <part_id>${category === 'aio_rad' ? ' --radiator' : ''} -o existing.glb\`로 내려받아 수정한다.`]
      : []),
    `  - 검수: \`${STUDIO_CLI} validate model.glb ${target} --json\``,
    '    종료 코드 0 = 통과, 2 = 검수 실패(JSON을 보고 자동 수정 후 재실행), 1 = 요청 실패, 64 = 인자 오류(1, 64는 모델을 고치지 말고 요청을 점검).',
    `  - 통과하면 \`${STUDIO_CLI} push model.glb ${target} --${mode} --draft --json\`을 실행하고 반환된 previewUrl을 사용자에게 전달한다.`,
    `  - CLI 파일이 없으면 Authorization: Bearer $SFFWIKI_TOKEN 헤더로 ${STUDIO_URL}/api/studio/validate → ${STUDIO_URL}/api/studio/submissions에 경로 A와 같은 필드를 보낸다.`,
  ];
}

/** Validate → self-fix → private draft → 3D preview link, for whichever access the agent has. */
function submissionWorkflow(category: RuleId, wikiTitle: string, mode: ModelingMode): string[] {
  const title = shellQuote(wikiTitle);
  return [
    '[검수]',
    '- .glb를 만든 뒤 아래 [제출]의 경로 A → B → C 중 사용할 수 있는 첫 경로로 서버 검수와 초안 업로드까지 직접 진행한다.',
    '- 자동 수정 루프: 검수 결과가 eligible: false면 validation.checks에서 severity가 "fail"인 항목의 label, detail을 읽고 build.py를 고쳐 다시 export 및 검수한다. eligible: true가 될 때까지 반복하고, "warn"도 가능하면 줄인다.',
    '- 인증(401/403), 요청 제한(429), 서버, 네트워크 오류는 모델 문제가 아니므로 형상을 고치지 않는다. 같은 fail이 수정해도 줄지 않으면 멈추고 원인을 보고한다.',
    '- 토큰(sff_pat_... / sff_upl_...)은 채팅, 로그, build.py, 커밋에 절대 출력하거나 저장하지 않는다. 환경변수로만 전달하고 명령에는 $SFFWIKI_TOKEN으로 적는다.',
    '',
    '[제출]',
    `- API category는 "${category}", 문서명은 ${title}를 사용한다.`,
    '- 반드시 초안(draft=true / --draft)으로 올린다. draft 없이 제출하면 즉시 게시될 수 있다. 최종 게시는 사용자가 3D 프리뷰를 확인한 뒤 직접 확정한다.',
    ...mcpPath(category, wikiTitle, mode),
    ...cliPath(category, title, mode),
    '경로 C — MCP와 토큰이 모두 없거나 오프라인인 경우',
    `  - 완성된 로컬 .glb의 절대 경로를 알려 주고, 사용자가 Build Studio(${STUDIO_URL}/)의 "3D 모델 올리기"에서 직접 업로드해 브라우저 검수(데이텀 v2) 후 제출하도록 안내한다.`,
    `- previewUrl이 /로 시작하면 앞에 ${STUDIO_ORIGIN}을 붙여 전달한다. 초안은 비공개이므로 제출한 SFFWiki 계정으로 로그인해 열도록 안내한다.`,
    '- 마지막에 검수 결과(verdict, 치수, 삼각형 수, 남은 warn)와 previewUrl 또는 로컬 파일 경로를 보고한다.',
  ];
}

function promptContext(input: ModelingPromptInput) {
  const ruleId = ruleCategory(input.category);
  return {
    ruleId,
    rule: rules.categories[ruleId],
    iface: resolveInterface(ruleId, input.mountInterface),
    dimensions: dimensionLine(readDims(input.dimensionsMm)),
    update: input.mode === 'update',
  };
}

export function buildModelingPrompt(input: ModelingPromptInput): string {
  const { ruleId, rule, iface, dimensions, update } = promptContext(input);
  const product = input.productName?.trim() || input.wikiTitle?.trim() || '미지정';
  const wikiTitle = input.wikiTitle?.trim() || product;
  const lines = [
    '너는 SFFWiki 3D Build Studio용 하드웨어 3D 모델을 만드는 Blender 4.x Python 모델링 엔지니어다.',
    '',
    '[역할 및 워크플로우]',
    `1. 내가 함께 제공하는 제품 사진 / 공식 링크 / 스펙 / 도면${update ? ' / 기존 .glb 파일' : ''}을 먼저 분석해 외곽 치수, 비례, 곡면, 단차, 패널 이음새, 컷아웃, I/O, 색상, LED 위치, 보이는 내부 구조를 파악한다.`,
    '2. 단순 박스나 대략적 형태(블록아웃)로 뭉개지 말고, 실제 사진의 미세 디테일(베벨, 챔퍼, 곡면 윤곽, 패널 간극, I/O 포트, 버튼, 고무발, 나사/리벳, 히트싱크 핀, 히트파이프, 팬 블레이드, 보이는 내부 섀시/브래킷 등)을 폴리곤 예산 안에서 최대한 정밀하게 살린 단일 Blender 4.x Python 스크립트 build.py를 작성한다 (bpy, bmesh, mathutils만 사용).',
    '3. 로컬에 Blender가 있으면 `blender -b --factory-startup --python build.py`로 직접 실행해 .glb(필요하면 .blend도)까지 생성한다. 실행할 수 없으면 실행 방법과 함께 build.py 전체를 제공한다.',
    '4. build.py 안의 자체 검증을 통과하고 전, 후, 좌, 우, 상, 하 모든 각도에서 실물 사진과 어색한 부분이나 단순화된 면이 없을 때까지 디테일과 치수를 다듬은 뒤, 아래 [검수] / [제출] 절차에 따라 초안 3D 프리뷰 링크(불가하면 로컬 .glb 경로)를 건넨다.',
    '',
    '[작업 유형]',
    update
      ? '- 기존 3D 모델 수정 (교체 제출) — 첨부된 기존 .glb 또는 스펙을 기준으로 형상, 디테일, 재질을 개선한다. 기존 mate_primary 원점, 축 방향, socket_* / port_* 위치와 extras는 그대로 유지한다.'
      : '- 신규 3D 모델 제작 — 아직 3D 모델이 없는 제품을 처음부터 만든다.',
    ...(update && input.existingModelNote?.trim() ? [`- 기존 모델 참고: ${input.existingModelNote.trim()}`] : []),
    '',
    '[대상]',
    `- 카테고리: ${input.category} (${rule.label})`,
    `- SFFWiki 문서명: ${wikiTitle}`,
    ...(product !== wikiTitle ? [`- 제품명: ${product}`] : []),
    `- 실측 치수 (W × D × H mm): ${dimensions}`,
    '',
    '[좌표계 / Mechanical Datum Contract v2]',
    `- assetSpecVersion: "${rules.datumNodes.assetSpecVersion}"`,
    `- ${rules.coordinateSystem.unit}. ${rules.coordinateSystem.upAxis} Up, ${rules.coordinateSystem.frontAxis} Front, ${rules.coordinateSystem.windowSideAxis} Window/Left, -Z Rear.`,
    `- ${rules.coordinateSystem.handedness}, 외부 면 노멀 ${rules.coordinateSystem.winding}.`,
    '- Export 전 Apply Scale (1,1,1). 음수 스케일 금지.',
    "- bpy.ops.export_scene.gltf(filepath=..., export_format='GLB', export_yup=True, export_extras=True, export_apply=True).",
    `- ${rules.datumNodes.mate} Empty를 로컬 원점 (0,0,0), 항등 회전, 단위 스케일에 둔다.`,
    `- mate_primary extras: {"role":"mate","mountInterface":"${iface}","assetSpecVersion":"${rules.datumNodes.assetSpecVersion}"}`,
    '- socket_* / port_* 는 6-DoF Empty(translation + quaternion)다. 장착은 mate_primary를 그 프레임에 일치시키는 한 번의 강체 결합이다.',
    '',
    `[카테고리별 원점 / 필수/선택 Empty — ${rule.label}]`,
    `mountInterface: "${iface}"`,
    categoryNarrative(input.category, iface),
    `필수 Empty: ${rule.requiredNodes.join(', ') || '없음'}`,
    `선택 Empty: ${rule.optionalNodes.join(', ') || '없음'}`,
    '',
    '[설명서·도면 부재 시 장착 위치 결정 규칙]',
    '- 근거 우선순위: 1) 공식 매뉴얼/도면 → 2) 다각도 실사·내부 조립 사진(후면 I/O·PCIe 슬롯 포함) → 3) 위키 인포박스/공식 스펙 → 4) 표준 PC 기구 폴백 규칙(임의 좌표 추정 금지).',
    ...Object.values(rules.modelingRules.noManualFallbackRules.categories[ruleId]).map(line => `- ${line}`),
    '',
    '[SFF_* PBR]',
    `- 재질명 프리픽스: ${rules.standardMaterialPrefixes.join(', ')}`,
    '- 순수 #000000 금지. Base Color 는 #14161a 이상.',
    '- Roughness >= 0.04. 예외는 SFF_Glass_Smoke (roughness 0.05, 투명도 0.14~0.18).',
    '- SFF_Perf_Mesh 는 2트라이 평면 + 알파맵이다. 실제 구멍 지오메트리를 만들지 않는다.',
    '- SFF_Case_Primary / SFF_Case_Secondary 는 케이스 색을 따른다. SFF_Case_Fixed_* 는 고정색이다.',
    '- SFF_LED_Fixed_* 는 출고 단색을 유지한다. SFF_LED_ARGB / SFF_LED_RGB_* 는 0이 아닌 emissive 로 스튜디오 RGB에 연동된다.',
    '',
    '[금지 사항]',
    '- 전원, PCIe, 24핀, 팬 등 내부 케이블을 모델링하지 않는다 (Studio가 동적으로 배선한다).',
    ruleId === 'aio_rad'
      ? '- AIO 라디에이터는 라디에이터와 팬만: 튜브와 워터블록/펌프를 넣지 않는다.'
      : '- AIO는 워터블록/펌프만: 튜브, 라디에이터, 팬을 넣지 않는다.',
    '- 케이스 안에 메인보드, GPU, PSU, 쿨러, RAM, 팬 등 다른 부품을 넣지 않는다.',
    '- 타공, 메시를 실제 구멍 배열로 뚫지 않는다 (SFF_Perf_Mesh 평면 사용).',
    '- 순수 검정(#000000) 재질, 조명, 카메라 오브젝트를 넣지 않는다.',
    '',
    '[폴리곤 / 용량 예산]',
    `- 삼각형 권장 ${rule.budgets.recTris} / 상한 ${rule.budgets.maxTris}`,
    `- 압축 후 .glb 목표 ${rule.budgets.targetBytes} bytes 이하. 텍스처 최대 ${rule.budgets.maxTexPx}px.`,
    '',
    '[build.py 내 자체 검증 및 시각 검수]',
    '- export 직전에 build.py 안에서 다음을 직접 계산해 출력하고, 하나라도 실패하면 고친 뒤 다시 실행한다:',
    `  - 필수 Empty 존재 (${rule.requiredNodes.join(', ') || 'mate_primary'}) 와 extras (role, mountInterface, assetSpecVersion)`,
    '  - 모든 오브젝트 Apply Scale (1,1,1), 음수 스케일 0개',
    '  - 바운딩 박스 치수가 [대상] 실측 치수와 ±5mm 이내',
    `  - 삼각형 수 ≤ ${rule.budgets.maxTris}, .glb 용량 예산`,
    '',
    ...submissionWorkflow(ruleId, product === '미지정' ? '<SFFWiki 문서명>' : wikiTitle, update ? 'update' : 'new'),
  ];
  if (input.notes?.trim()) {
    lines.push('', '[추가 메모]', input.notes.trim());
  }
  lines.push('', '[참고 자료 입력란]', REFERENCE_SLOT, '');
  return `${lines.join('\n').trim()}\n`;
}

export interface GptPluginPromptInput {
  category: ModelingPromptCategory;
  wikiTitle?: string;
  mode?: ModelingMode;
  dimensionsMm?: ModelingPromptInput['dimensionsMm'];
  mountInterface?: string;
  /** false = pending or logged-out: MCP tools are unavailable, only web upload to the review queue. */
  canPublish?: boolean;
  /** Defaults to 'pending' when `canPublish` is false, otherwise 'approved'. */
  accountState?: GptPluginAccountState;
}

export type GptPluginAccountState = 'approved' | 'pending' | 'logged_out';

function webUploadPrompt(task: string, spec: string[], update: boolean, loggedOut: boolean): string {
  return [
    loggedOut
      ? `${task}하려고 해. 아직 SFFWiki에 로그인하지 않은 상태야.`
      : `${task}하려고 해. 내 SFFWiki 계정은 가입 승인 대기 중이야.`,
    ...spec,
    loggedOut
      ? '- SFFWiki MCP 3D 도구는 승인된 회원 전용이므로 MCP 3D 도구를 호출하지 마.'
      : '- SFFWiki MCP 3D 도구(생성, 업로드 세션, 등록)는 승인된 SFFWiki 회원 전용이라 지금은 호출하지 마.',
    `- 대신 로컬 Blender에서 ${update ? '기존 모델의 원점, 소켓 규약을 유지해 수정한 ' : ''}.glb를 제작하도록 도와줘. 상세 규격은 Build Studio의 "표준 모델링 프롬프트" 탭에 있어.`,
    loggedOut
      ? `- 완성된 .glb는 내가 로그인 없이 Build Studio 웹(${STUDIO_URL}/?mode=submit)에서 올려 검수 대기열에 제출할게.`
      : `- 완성된 .glb는 내가 Build Studio 웹(${STUDIO_URL}/?mode=submit)에서 직접 올려 검수 대기열에 제출할게.`,
    loggedOut
      ? '- MCP는 SFFWiki에 로그인하고 DCinside upza 갤러리에서 가입 승인을 받은 뒤에 사용할 수 있어.'
      : '- MCP는 DCinside upza 갤러리에서 가입 승인을 받은 뒤에 사용할 수 있어.',
  ].join('\n') + '\n';
}

/**
 * Short instruction for any SFFWiki MCP client (ChatGPT, Claude, Codex, Cursor, etc.): local
 * Blender + upload session, or server-side generate_3d_model → register_3d_model. The MCP server
 * rejects pending accounts (approval_pending), so they get local modeling + web upload instructions instead.
 */
export function buildGptPluginPrompt(input: GptPluginPromptInput): string {
  const { ruleId: apiCategory, rule, iface, dimensions, update } = promptContext(input);
  const title = input.wikiTitle?.trim() || '(제품명)';
  const task = `"${title}" ${rule.label} 3D 모델을 ${update ? '수정(기존 모델 교체)' : '새로 제작'}`;
  const spec = [
    `- 카테고리: ${apiCategory} / mountInterface: ${iface} / 실측 치수(W × D × H): ${dimensions}`,
    '- 공식 다각도 사진과 스펙을 먼저 조사해 실제 mm 치수와 비례를 맞추고, 단순 박스 형태로 대충 만들지 말고 곡면, 베벨, 단차, 패널 이음새, 컷아웃, I/O, 고무발, 히트싱크/팬, 보이는 내부 구조까지 실물 디테일을 최대한 정밀하게 살려줘.',
  ];
  const state = input.accountState ?? 'approved';
  if (input.canPublish === false || state !== 'approved') {
    return webUploadPrompt(task, spec, update, state === 'logged_out');
  }
  const quoted = JSON.stringify(title);
  const pageArgs = `page_title=${quoted}, category="${apiCategory}"`;
  return [
    `SFFWiki MCP로 ${task}해줘.`,
    ...spec,
    ...(update
      ? [
        `- 먼저 get_3d_model_info(title=${quoted}, category="${apiCategory}")로 현재 모델의 GLB, 치수, 필수 노드와 SFFWiki 모델링 규칙(specRules/modelingRules)을 확인해줘.`,
        '- 기존 모델의 원점, 소켓 규약은 유지하고, existing_model의 renderJobId 설계가 있으면 참고해 개선해줘.',
      ]
      : [
        '- 아직 3D 모델이 없는 제품이야.',
        `- 먼저 get_3d_model_info(title=${quoted}, category="${apiCategory}")로 해당 카테고리의 specRules(원점 범위·필수 노드)와 modelingRules(표준 소켓 회전·설명서 부재 시 폴백 배치 규칙)를 확인해줘.`,
      ]),
    `- 로컬 Blender를 쓸 수 있으면: ${update ? '기존 GLB를 내려받아 수정한 뒤' : '.glb를 만든 뒤'} create_model_upload_session(title=${quoted}, category="${apiCategory}")의 validateUrl로 eligible: true까지 검수/수정하고, submitUrl에 draft=true로 올려 previewUrl을 알려줘. 게시는 내가 프리뷰를 보고 확정할게. 토큰은 채팅에 출력하지 마.`,
    '- 로컬 Blender가 없으면 아래 서버 렌더 방식으로 진행해줘.',
    `- generate_3d_model(${pageArgs}, shapes=[...], publish=false)로 먼저 렌더해 6면 검수 시트와 validation을 실제 사진과 대조하고, 단순화되거나 어색한 디테일이 있으면 보완해 다시 렌더해줘.`,
    `- 검증이 통과하면 register_3d_model(${pageArgs}, job_id=..., submission_type="${update ? 'update' : 'new'}", publish=true)로 즉시 게시해줘. 위키 문서가 없으면 최소 초안 문서가 자동 생성돼.`,
  ].join('\n') + '\n';
}
