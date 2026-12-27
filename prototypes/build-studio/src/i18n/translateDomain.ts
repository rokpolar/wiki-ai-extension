import type {
  CableStyleId,
  CameraAngleId,
  CustomFinishTextureId,
  PartCategory,
  StudioPresetId,
} from '../engine/domain/types';
import { CATEGORY_LABELS } from '../engine/domain/hardwareCatalog';
import { CAMERA_PRESETS, STUDIO_PRESETS } from '../engine/domain/presets';
import { CABLE_STYLES } from '../engine/assembly/cableStyles';
import { CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS, TWO_TONE_SWATCHES } from '../engine/rendering/caseMaterials';
import { SANDBOX_CATEGORY_BUDGETS, type SandboxAssetCategory } from '../engine/domain/glbValidator';
import type { Locale } from './types';

const EN_CATEGORIES: Record<PartCategory, string> = {
  mobo: 'Motherboard',
  ram: 'Memory (RAM)',
  gpu: 'Graphics Card (GPU)',
  psu: 'Power Supply (PSU)',
  cooler: 'CPU Cooler',
  fan_top: 'Top Fans',
  fan_rear: 'Rear Fan',
};

export function translateCategory(category: PartCategory, locale: Locale): string {
  return locale === 'en' ? EN_CATEGORIES[category] : CATEGORY_LABELS[category];
}

const EN_STUDIO_PRESETS: Record<StudioPresetId, string> = {
  'white-studio': 'White Cyclorama Studio',
  'dark-gaming': 'Dark Gaming Deskmat',
  'daylight-desk': 'Daylight Oak Desk',
};

export function translateStudioPreset(id: StudioPresetId, locale: Locale): string {
  return locale === 'en' ? (EN_STUDIO_PRESETS[id] ?? STUDIO_PRESETS[id].label) : STUDIO_PRESETS[id].label;
}

const EN_CAMERA_PRESETS: Record<CameraAngleId, string> = {
  hero: '3/4 View',
  front: 'Front',
  'side-window': 'Side',
  rear: 'Rear',
  'top-iso': 'Top',
  interior: 'Interior',
};

export function translateCameraPreset(id: CameraAngleId, locale: Locale): string {
  return locale === 'en' ? (EN_CAMERA_PRESETS[id] ?? CAMERA_PRESETS[id].label) : CAMERA_PRESETS[id].label;
}

const EN_CABLE_STYLES: Record<CableStyleId, string> = {
  'carbon-black': 'Black',
  'titanium-grey': 'Grey',
  'black-vermilion': 'Red Accent',
  'unsleeved-silicon': 'Unsleeved',
  'silver-plated': 'Silver',
  'pure-white': 'White',
};

export function translateCableStyle(id: CableStyleId, locale: Locale): string {
  return locale === 'en' ? (EN_CABLE_STYLES[id] ?? CABLE_STYLES[id].label) : CABLE_STYLES[id].label;
}

const EN_TEXTURE_PRESETS: Record<CustomFinishTextureId, { label: string; shortLabel: string }> = {
  anodized: { label: 'Anodized Aluminum', shortLabel: 'Anodized' },
  'powder-coat': { label: 'Powder Coat', shortLabel: 'Powder' },
  'cerakote-matte': { label: 'Cerakote Matte', shortLabel: 'Cerakote' },
  'brushed-metal': { label: 'Brushed Metal', shortLabel: 'Brushed' },
  'satin-gloss': { label: 'Satin Gloss', shortLabel: 'Satin' },
};

export function translateTexturePreset(
  id: CustomFinishTextureId,
  locale: Locale,
): { label: string; shortLabel: string } {
  if (locale === 'en' && EN_TEXTURE_PRESETS[id]) return EN_TEXTURE_PRESETS[id];
  const found = CUSTOM_TEXTURE_PRESETS.find((p) => p.id === id);
  return { label: found?.label ?? id, shortLabel: found?.shortLabel ?? id };
}

const EN_PAINT_SWATCHES: Record<string, string> = {
  'stealth-black': 'Stealth Black',
  'arctic-white': 'Arctic White',
  'sakura-pink': 'Sakura Pink',
  'ocean-blue': 'Ocean Blue',
  'forest-green': 'Forest Green',
  'sunset-orange': 'Sunset Orange',
  titanium: 'Titanium Grey',
  champagne: 'Champagne Gold',
  'silver-black': 'Silver / Black',
  'white-walnut': 'White / Walnut',
  'titanium-obsidian': 'Titanium / Obsidian',
  'champagne-graphite': 'Champagne / Graphite',
  'black-copper': 'Black / Copper',
  'navy-silver': 'Navy / Silver',
};

export function translatePaintSwatch(id: string, locale: Locale): string {
  if (locale === 'en' && EN_PAINT_SWATCHES[id]) return EN_PAINT_SWATCHES[id];
  return [...CUSTOM_COLOR_SWATCHES, ...TWO_TONE_SWATCHES].find((s) => s.id === id)?.label ?? id;
}

const EN_SIDE_PANEL_LABELS: Record<string, string> = {
  '창 측판': 'Window Panel',
  '강화유리 측판': 'Tempered Glass',
  '접합유리 측판': 'Laminated Glass',
  '좌측 패널': 'Left Panel',
  '패브릭 쉘': 'Fabric Shell',
  '측면 메쉬': 'Side Mesh',
  '양측 패널': 'Side Panels',
  '양측 메쉬': 'Mesh Panels',
};

export function translateSidePanelLabel(label: string, locale: Locale): string {
  if (locale !== 'en') return label;
  return EN_SIDE_PANEL_LABELS[label] ?? label;
}

const EN_SANDBOX_CATEGORIES: Record<SandboxAssetCategory, string> = {
  case: 'PC Case',
  mobo: 'Motherboard',
  ram: 'Memory (RAM)',
  gpu: 'Graphics Card (GPU)',
  psu: 'Power Supply (PSU)',
  cooler: 'CPU Cooler',
  aio: 'AIO Liquid Cooler',
  aio_rad: 'AIO Radiator',
  fan_top: 'Top / Case Fan',
  fan_rear: 'Rear Fan',
};

export function translateSandboxCategory(category: SandboxAssetCategory, locale: Locale): string {
  return locale === 'en' ? EN_SANDBOX_CATEGORIES[category] : SANDBOX_CATEGORY_BUDGETS[category].label;
}

const EN_SOCKET_BASE_LABELS: Record<string, string> = {
  '메인보드': 'Motherboard',
  'CPU': 'CPU',
  'AIO 라디에이터': 'AIO Radiator',
  '그래픽카드 (라이저)': 'GPU (Riser)',
  '그래픽카드 (PCIe)': 'GPU (PCIe)',
  '그래픽카드 (수직 라이저)': 'GPU (Vertical Riser)',
  '그래픽카드': 'GPU',
  '파워 (SFX)': 'PSU (SFX)',
  '파워 (전면 SFX)': 'PSU (Front SFX)',
  '파워 (측면 SFX)': 'PSU (Side SFX)',
  '파워 (ATX 브래킷)': 'PSU (ATX Bracket)',
  '파워 (Flex ATX)': 'PSU (Flex ATX)',
  '파워': 'PSU',
  'CPU 쿨러': 'CPU Cooler',
  'RAM 슬롯': 'RAM Slot',
  '상단 팬': 'Top Fan',
  '하단 팬': 'Bottom Fan',
  '후면 팬': 'Rear Fan',
  '전면 팬': 'Front Fan',
  '측면 팬': 'Side Fan',
};

export function translateSocketLabel(label: string, locale: Locale): string {
  if (locale !== 'en') return label;
  const suffixMatch = /^(.*?)( #\d+)$/.exec(label);
  const base = suffixMatch ? suffixMatch[1] : label;
  const suffix = suffixMatch ? suffixMatch[2] : '';
  const translated = EN_SOCKET_BASE_LABELS[base];
  return translated ? `${translated}${suffix}` : label;
}

const EN_ROTATE_LABELS: Record<string, string> = {
  '흡기로 반전': 'Flip to Intake',
  '배기로 반전': 'Flip to Exhaust',
  'PSU 팬 원위치': 'Reset PSU Fan',
  'PSU 팬 반전': 'Flip PSU Fan',
  'GPU 수평 장착': 'Mount GPU Horizontally',
  'GPU 수직 장착': 'Mount GPU Vertically',
  'AIO 호스 90° 회전': 'Rotate AIO Tubes 90°',
  '쿨러 90° 회전': 'Rotate Cooler 90°',
};

export function translateRotateLabel(label: string, locale: Locale): string {
  if (locale !== 'en') return label;
  return EN_ROTATE_LABELS[label] ?? label;
}

/**
 * Translates Korean compatibility / mount warnings emitted by the domain engine into English
 * when `locale === 'en'`, while preserving original Korean messages unchanged for `locale === 'ko'`.
 */
export function translateEngineWarning(message: string, locale: Locale): string {
  if (locale !== 'en') return message;

  // Exact matches
  const exact: Record<string, string> = {
    'ATX 파워 길이 초과': 'ATX PSU exceeds case length limit',
    'LP-P8 기본 상단은 120mm 전용입니다. 240mm 구성은 측면 레일과 SFX 브래킷 위치 변경이 필요합니다.':
      'LP-P8 default top mount supports 120mm only. A 240mm setup requires side rail and SFX bracket relocation.',
    'T1 역방향 장착은 보드 쪽 12mm 슬림 팬과 전원 쪽 25mm 팬이 필요합니다. 기본 팬 두 개는 장착할 수 없습니다.':
      'FormD T1 inverted mount requires a 12mm slim fan on the motherboard side and a 25mm fan on the PSU side. Two standard fans will not fit.',
    '타워형 쿨러는 T1 측판 사이 공간에 장착 불가 (로우프로파일/AIO만 가능)':
      'Tower coolers cannot fit inside FormD T1 side clearance (low-profile air or AIO only).',
    'T1은 후면 팬 소켓이 없어 후면 팬 선택은 3D에 표시되지 않습니다.':
      'FormD T1 has no rear fan socket; rear fan selection is not rendered in 3D.',
    '부품을 선택하면 위키 스펙 기준 참고 호환성이 표시됩니다.':
      'Select components to see reference compatibility based on wiki specs.',
    '측면 라디에이터와 간섭을 피하기 위해 전면 SFX 브래킷을 사용합니다.':
      'Using front SFX bracket to avoid interference with the side radiator.',
    '상단 140mm 팬은 Mini-ITX 상단 방열판/커넥터와 근접 간섭 가능 (120mm 권장)':
      'Top 140mm fan may interfere with Mini-ITX top VRM heatsinks/headers (120mm recommended).',
    '후면 상단 92×25mm 팬은 상판 및 상단 팬 레일(S04)과 간섭 가능 (단일 슬림 권장)':
      'Rear top 92×25mm fan may interfere with top panel and fan rail (S04); single slim fan recommended.',
    'GPU 두께가 57mm를 넘어 측면 기본 팬 2개를 분리했습니다.':
      'GPU thickness exceeds 57mm; detached 2 default side fans.',
  };
  if (exact[message]) return exact[message];

  let m: RegExpExecArray | null;

  // Motherboard unsupported
  if ((m = /^(.+?) 메인보드 미지원(?:\s*[,/\-\u00b7]\s*)(.+)$/.exec(message))) {
    return `${m[1]} motherboard not supported - ${m[2]}`;
  }
  // Vertical GPU + air cooler conflict
  if ((m = /^수직 GPU 장착 시 (.+?)\((\d+(?:\.\d+)?)mm\) 공랭 쿨러와 간섭합니다 \(로우프로파일 또는 AIO 권장\)$/.exec(message))) {
    return `Vertical GPU mount interferes with ${m[1]} (${m[2]}mm) air cooler (low-profile or AIO recommended)`;
  }
  // PSU socket interface mismatch (catalog)
  if ((m = /^(.+?) 파워\((.+?)\)는 (.+?)의 PSU 소켓\((.+?)\)과 인터페이스가 맞지 않아 장착되지 않습니다$/.exec(message))) {
    return `${m[1]} PSU (${m[2]}) is incompatible with ${m[3]} PSU socket (${m[4]}) and was not mounted`;
  }
  // Hardware mounter socket interface mismatch
  if ((m = /^(.+?)\((.+?)\)은\(는\) (.+?)의 소켓\((.+?)\)과 인터페이스가 맞지 않아 장착되지 않았습니다$/.exec(message))) {
    return `${m[1]} (${m[2]}) is incompatible with ${m[3]} socket (${m[4]}) and was not mounted`;
  }
  // PSU form factor unsupported
  if ((m = /^(.+?) 파워는 (.+?) 미지원 \(지원: (.+?)\)$/.exec(message))) {
    return `${m[1]} PSU is not supported by ${m[2]} (supported: ${m[3]})`;
  }
  // PSU wattage < GPU recommended
  if ((m = /^파워 (\d+)W < (.+?) 권장 (\d+)W$/.exec(message))) {
    return `PSU ${m[1]}W is below recommended ${m[3]}W for ${m[2]}`;
  }
  // AIO radiator spec unknown
  if ((m = /^AIO 라디에이터 규격 스펙 미상 \((.+?) 지원: (.+?) 확인 필요\)$/.exec(message))) {
    const sup = m[2] === '케이스 사양' ? 'check case spec' : m[2];
    return `AIO radiator size unknown (${m[1]} supports: ${sup})`;
  }
  // Radiator unsupported
  if ((m = /^(\d+)mm 라디에이터는 (.+?)에서 미지원 \(지원: (.+?)\)$/.exec(message))) {
    return `${m[1]}mm radiator is not supported in ${m[2]} (supported: ${m[3]})`;
  }
  // Radiator fan size mismatch
  if ((m = /^(\d+)mm 라디에이터에는 (\d+)mm 팬이 필요합니다 \(현재 선택: (\d+)mm\)$/.exec(message))) {
    return `${m[1]}mm radiator requires ${m[2]}mm fans (selected: ${m[3]}mm)`;
  }
  // AIO stack thickness exceeded
  if ((m = /^AIO 라디\+팬 총 두께 ([\d.]+)mm 초과 \(라디 (.+?)mm \+ 팬 ([\d.]+)mm = ([\d.]+)mm > (.+?) 한도 ([\d.]+)mm(?:\s*[,/\-\u00b7]\s*)(.+?)\)$/.exec(message))) {
    const rad = m[2].replace('가정 ', 'est. ');
    const hint = m[7].includes('15mm')
      ? '15mm slim fans (e.g. NF-A12x15) or 20mm slim radiator recommended'
      : '20mm ultra-slim radiator (e.g. TX240) required';
    return `AIO rad+fan stack exceeds limit by ${m[1]}mm (rad ${rad}mm + fan ${m[3]}mm = ${m[4]}mm > ${m[5]} max ${m[6]}mm, ${hint})`;
  }
  // Cooler / AIO pump height exceeded
  if ((m = /^(AIO 펌프 높이|CPU 쿨러) ([\d.]+)mm 초과 \(지원 ([\d.]+)mm \/ 선택 ([\d.]+)mm\)$/.exec(message))) {
    const prefix = m[1] === 'AIO 펌프 높이' ? 'AIO pump height' : 'CPU cooler height';
    return `${prefix} exceeds limit by ${m[2]}mm (max ${m[3]}mm / selected ${m[4]}mm)`;
  }
  // AIO pump height unknown
  if ((m = /^AIO 펌프 높이 스펙 미상 \(3D는 52mm 가정(?:\s*[,/\-\u00b7]\s*)지원 ([\d.]+)mm 확인 필요\)$/.exec(message))) {
    return `AIO pump height unknown (3D assumes 52mm, verify ${m[1]}mm clearance)`;
  }
  // GPU height > maxHeight
  if ((m = /^GPU 높이 ([\d.]+)mm > ([\d.]+)mm$/.exec(message))) {
    return `GPU height ${m[1]}mm > max ${m[2]}mm`;
  }
  // GPU length exceeded
  if ((m = /^GPU 길이 ([\d.]+)mm 초과 \(지원 (?:약 )?([\d.]+)mm \/ 선택 ([\d.]+)mm\)$/.exec(message))) {
    return `GPU length exceeds limit by ${m[1]}mm (max ${m[2]}mm / selected ${m[3]}mm)`;
  }
  // GPU thickness > max
  if ((m = /^GPU 두께 ([\d.]+)mm > ([\d.]+)mm$/.exec(message))) {
    return `GPU thickness ${m[1]}mm > max ${m[2]}mm`;
  }
  // GPU slots warning
  if ((m = /^GPU 두께 ([\d.]+)슬롯 \(권장 최대 ([\d.]+)슬롯\)$/.exec(message))) {
    return `GPU thickness ${m[1]}-slot (recommended max ${m[2]}-slot)`;
  }
  // T1 GPU height (width)
  if ((m = /^GPU 높이\(카드 폭\) ([\d.]+)mm > 약 ([\d.]+)mm 내부 여유$/.exec(message))) {
    return `GPU height (width) ${m[1]}mm > ~${m[2]}mm internal clearance`;
  }
  // T1 GPU thickness > spine
  if ((m = /^GPU 두께 ([\d.]+)mm > 스파인 ([\d.]+)슬롯 한도 ([\d.]+)mm$/.exec(message))) {
    return `GPU thickness ${m[1]}mm > ${m[2]}-slot spine limit ${m[3]}mm`;
  }
  // T1 Cooler / AIO pump > spine
  if ((m = /^(AIO 펌프 높이|CPU 쿨러 높이) ([\d.]+)mm > 스파인 ([\d.]+)슬롯 한도 ([\d.]+)mm \(P04 측판 간섭\)$/.exec(message))) {
    const prefix = m[1] === 'AIO 펌프 높이' ? 'AIO pump height' : 'CPU cooler height';
    return `${prefix} ${m[2]}mm > ${m[3]}-slot spine limit ${m[4]}mm (side panel interference)`;
  }
  // T1 RAM > spine
  if ((m = /^램 높이 ([\d.]+)mm > 스파인 ([\d.]+)슬롯 한도 ([\d.]+)mm$/.exec(message))) {
    return `RAM height ${m[1]}mm > ${m[2]}-slot spine limit ${m[3]}mm`;
  }
  // T1 bottom dual fan rail
  if ((m = /^하단 듀얼 팬 레일은 120mm 기준 \(선택 (\d+)mm는 겹침\)$/.exec(message))) {
    return `Bottom dual fan rail is sized for 120mm (selected ${m[1]}mm overlaps)`;
  }
  if ((m = /^하단 팬 두께 ([\d.]+)mm > 레일 여유 ([\d.]+)mm \(하판 간섭\)$/.exec(message))) {
    return `Bottom fan thickness ${m[1]}mm > rail clearance ${m[2]}mm (bottom panel interference)`;
  }

  return message;
}
