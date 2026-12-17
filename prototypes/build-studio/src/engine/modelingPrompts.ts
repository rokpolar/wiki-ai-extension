import rules from '../../backend/data/asset_compat_rules.json';
import type { SandboxAssetCategory } from './glbValidator';

/**
 * Copy-ready Mechanical Datum Contract v2 prompts for people modeling outside the Web Plugin
 * (Blender, GPT, Claude, CAD). Wording follows asset_compat_rules.json.
 */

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
}

const INTERFACE_ALIASES: Record<string, string> = {
  case: rules.mountInterfaces.case,
  mobo: rules.mountInterfaces.mobo,
  gpu: rules.mountInterfaces.gpu,
  cooler: rules.mountInterfaces.cooler,
  aio: rules.mountInterfaces.cooler,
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
        `필수 6-DoF 소켓 socket_mobo_itx 의 mountInterface 는 "${rules.mountInterfaces.mobo}".`,
        '선택 소켓: socket_psu_sfx, socket_psu_atx, socket_gpu_pcie, socket_fan_top_1, socket_fan_top_2, socket_fan_rear_1, socket_fan_rear_2, socket_rad_top.',
        '소켓 extras: role, mountInterface, exclusiveGroup, followPartPrefix, spineFactor, extraTravel(미터), assetSpecVersion "2.0".',
        `팬 소켓 extras: zone (${fan.zones.join(' | ')}), sizes_mm (${fan.sizesMm.join(', ')}), max_thickness_mm > 0, default_dir (${fan.defaultDirs.join(' | ')}), rad_support_mm (${fan.radSupportMm.join(' | ')}), rad_max_stack_mm.`,
        '분해 패널에는 label, part, travel(mm) 를 둔다. 타공은 SFF_Perf_Mesh 2트라이 평면.',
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
        '워터블록만 모델링한다. 라디에이터, 팬, 튜브는 넣지 않는다.',
        '필수 6-DoF 포트 port_tube_1, port_tube_2 (서로 2mm 이상 간격).',
        `선택 port_rad_1, port_rad_2. 라디에이터 mountInterface 는 "${rules.mountInterfaces.rad}".`,
        '펌프 RGB 는 SFF_LED_ARGB 또는 SFF_LED_RGB_* 와 0이 아닌 emissive.',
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

export function buildModelingPrompt(input: ModelingPromptInput): string {
  const ruleId = ruleCategory(input.category);
  const rule = rules.categories[ruleId];
  const iface = resolveInterface(ruleId, input.mountInterface);
  const dims = readDims(input.dimensionsMm);
  const product = input.productName?.trim() || '미지정';
  const fan = rules.socketFanExtrasSchema;
  const lines = [
    '너는 SFFWiki 3D Build Studio용 Blender 4.x Python 모델링 엔지니어다.',
    'Web Plugin 없이 Blender / GPT / Claude / CAD로 만드는 부품도 Mechanical Datum Contract v2를 따르면 수동 좌표 보정 없이 결착된다.',
    '실제 제품 스펙(mm)에 기반한 포토리얼 로우~미드폴리 모델의 단일 build.py를 작성하고 .glb로 내보내라.',
    '',
    '[대상]',
    `- 카테고리: ${input.category} (${rule.label})`,
    `- 제품명: ${product}`,
    `- 치수 (W × D × H mm): ${dimensionLine(dims)}`,
    '',
    '[좌표계 · Mechanical Datum Contract v2]',
    `- assetSpecVersion: "${rules.datumNodes.assetSpecVersion}"`,
    `- ${rules.coordinateSystem.unit}. ${rules.coordinateSystem.upAxis} Up, ${rules.coordinateSystem.frontAxis} Front, ${rules.coordinateSystem.windowSideAxis} Window/Left, -Z Rear.`,
    `- ${rules.coordinateSystem.handedness}, 외부 면 노멀 ${rules.coordinateSystem.winding}.`,
    '- Export 전 Apply Scale (1,1,1). 음수 스케일 금지.',
    "- bpy.ops.export_scene.gltf(filepath=..., export_format='GLB', export_yup=True, export_extras=True, export_apply=True). 조명·카메라는 넣지 않는다.",
    `- ${rules.datumNodes.mate} Empty를 로컬 원점 (0,0,0), 항등 회전, 단위 스케일에 둔다.`,
    `- mate_primary extras: {"role":"mate","mountInterface":"${iface}","assetSpecVersion":"${rules.datumNodes.assetSpecVersion}"}`,
    '- socket_* / port_* 는 6-DoF Empty(translation + quaternion)다. 장착은 mate_primary를 그 프레임에 일치시키는 한 번의 강체 결합이다.',
    '',
    `[${rule.label} 원점 · 노드]`,
    `mountInterface: "${iface}"`,
    categoryNarrative(input.category, iface),
    `필수 Empty: ${rule.requiredNodes.join(', ') || '없음'}`,
    `선택 Empty: ${rule.optionalNodes.join(', ') || '없음'}`,
    '',
    '[SFF_* PBR]',
    `- 재질명 프리픽스: ${rules.standardMaterialPrefixes.join(', ')}`,
    '- 순수 #000000 금지. Base Color 는 #14161a 이상.',
    '- Roughness >= 0.04. 예외는 SFF_Glass_Smoke (roughness 0.05, 투명도 0.14~0.18).',
    '- SFF_Perf_Mesh 는 2트라이 평면 + 알파맵이다. 실제 구멍 지오메트리를 만들지 않는다.',
    '- SFF_Case_Primary / SFF_Case_Secondary 는 케이스 색을 따른다. SFF_Case_Fixed_* 는 고정색이다.',
    '- SFF_LED_Fixed_* 는 출고 단색을 유지한다. SFF_LED_ARGB / SFF_LED_RGB_* 는 0이 아닌 emissive 로 스튜디오 RGB에 연동된다.',
    '',
    '[폴리곤 · 용량 예산]',
    `- 삼각형 권장 ${rule.budgets.recTris} / 상한 ${rule.budgets.maxTris}`,
    `- 압축 후 .glb 목표 ${rule.budgets.targetBytes} bytes 이하. 텍스처 최대 ${rule.budgets.maxTexPx}px.`,
    '',
    '[검수]',
    '- node scripts/normalize-datum.mjs --audit',
    '- Build Studio 브라우저 검증기(3D 모델 올리기)에서 필수 Empty 누락과 음수 스케일은 FAIL 이다.',
    `- 팬 소켓을 둘 경우 zone (${fan.zones.join(' | ')}) 과 sizes_mm, max_thickness_mm, default_dir 를 함께 적는다.`,
  ];
  if (input.notes?.trim()) {
    lines.push('', '[추가 메모]', input.notes.trim());
  }
  return `${lines.join('\n').trim()}\n`;
}
