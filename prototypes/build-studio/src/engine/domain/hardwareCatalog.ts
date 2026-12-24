import { parts as seedParts } from '../../../backend/data/sffwiki_seed.json';
import {
  getSeedCase,
  FORMD_T1_LIMITS,
  LP_P8_LIMITS,
  getCaseDefinition,
  getCaseSpineLimits,
  getCaseSpineModes,
} from './caseRegistry';
import { getCaseProfile } from './caseProfiles';
import { deriveMountInterface } from '../assembly/matingSystem';
import type {
  BuildSelection,
  CaseId,
  CompatibilityNotice,
  HardwareCatalogItem,
  MountOptions,
  PartCategory,
  SpineModeLimits,
  SpineSlotMode,
} from './types';

export { LP_P8_LIMITS };

/**
 * Fallback catalog, derived 1:1 from `backend/data/sffwiki_seed.json` (single source of truth).
 * Dev/test stand-in parts are never part of the public fallback; tests inject them through
 * `setRuntimeCatalog()` (see tests/frontend/fixtures_dev_parts.ts).
 * `setRuntimeCatalog()` can also replace it with the backend/DB catalog.
 */
export const HARDWARE_CATALOG: HardwareCatalogItem[] = (seedParts as unknown as HardwareCatalogItem[]).map(normalizeCatalogItem);

function normalizeCatalogItem(raw: HardwareCatalogItem): HardwareCatalogItem {
  return {
    ...raw,
    coolerStyle: raw.coolerStyle ?? raw.specs?.coolerStyle,
    formFactor: raw.formFactor ?? raw.specs?.formFactor,
    tdpW: raw.tdpW ?? raw.specs?.tdpW,
    recommendedPsuW: raw.recommendedPsuW ?? raw.specs?.recommendedPsuW,
  };
}

export const CATEGORY_LABELS: Record<PartCategory, string> = {
  mobo: '메인보드',
  ram: '메모리 (RAM)',
  gpu: '그래픽카드',
  psu: '파워 (PSU)',
  cooler: 'CPU 쿨러',
  fan_top: '상단 팬',
  fan_rear: '후면 팬',
};

let runtimeCatalog: HardwareCatalogItem[] | null = null;

/** Replace the active catalog (e.g. with backend/DB items). Pass null or [] to restore the fallback. */
export function setRuntimeCatalog(items: HardwareCatalogItem[] | null): void {
  if (!items || items.length === 0) {
    runtimeCatalog = null;
    return;
  }
  runtimeCatalog = items.map(normalizeCatalogItem);
}

export function getCatalogItems(): HardwareCatalogItem[] {
  return runtimeCatalog ?? HARDWARE_CATALOG;
}

export function getCatalogItem(id: string | null): HardwareCatalogItem | null {
  if (!id) return null;
  return getCatalogItems().find((item) => item.id === id) ?? null;
}

export function getItemsByCategory(category: PartCategory): HardwareCatalogItem[] {
  return getCatalogItems().filter((item) => item.category === category);
}

function gpuThicknessMm(item: HardwareCatalogItem): number | undefined {
  if (item.specs.heightMm) return item.specs.heightMm;
  if (item.specs.slots) return item.specs.slots * FORMD_T1_LIMITS.mmPerSlot;
  return undefined;
}

export function ridgeStockFansFit(gpu: HardwareCatalogItem | null | undefined, sideRadiator: boolean): boolean {
  return !sideRadiator && (!gpu || (gpuThicknessMm(gpu) ?? 0) <= 57);
}

/** Spine modes (ascending) where `ok(limits)` holds, or [] */
function spineModesWhere(
  ok: (limits: SpineModeLimits) => boolean
): SpineSlotMode[] {
  return getCaseSpineModes('formd-t1').filter(ok).map((limits) => limits.mode);
}

function spineSuggestion(modes: SpineSlotMode[], what: string): string {
  if (modes.length === 0) return `${what}: 어떤 스파인 위치에서도 장착 불가`;
  const lo = modes[0];
  const hi = modes[modes.length - 1];
  return lo === hi
    ? `${what}: 스파인 ${lo.toFixed(2)}슬롯으로 이동하면 장착 가능`
    : `${what}: 스파인 ${lo.toFixed(2)}~${hi.toFixed(2)}슬롯 범위에서 장착 가능`;
}

/**
 * SFFWiki DB-spec based reference compatibility check (not 3D mesh collision).
 * LP-P8 keeps the Phase 1 rules; FormD T1 adds spine-slot-dependent GPU/cooler/RAM envelopes
 * (derived estimates, see caseRegistry.ts) with spine position suggestions.
 */
export function evaluateCompatibility(
  selection: BuildSelection,
  caseId: CaseId = 'lp-p8',
  spineSlotMode: SpineSlotMode = 3.0,
  mountOptions?: MountOptions
): CompatibilityNotice[] {
  const profile = getCaseProfile(caseId);
  const notices = profile.usesT1CompatibilityEvaluator
    ? evaluateT1(selection, spineSlotMode)
    : evaluateDirect(selection, caseId);
  const board = getCatalogItem(selection.mobo);
  const ff = board?.formFactor ?? board?.specs.formFactor;
  if (ff && !getSeedCase(caseId).supportedMotherboards.includes(ff)) {
    notices.push({ level: 'warn', message: ff + ' 메인보드 미지원 - ' + getCaseDefinition(caseId).name });
  }
  if (mountOptions?.gpuMountMode === 'vertical' && selection.gpu && getCaseDefinition(caseId).supportsVerticalGpu) {
    const cooler = getCatalogItem(selection.cooler);
    const isAio = Boolean(cooler && (cooler.coolerStyle ?? cooler.specs.coolerStyle) === 'aio');
    if (cooler && !isAio && (cooler.specs.heightMm ?? 0) > 70) {
      notices.push({
        level: 'warn',
        message: `수직 GPU 장착 시 ${cooler.name.replace(' ★', '')}(${cooler.specs.heightMm}mm) 공랭 쿨러와 간섭합니다 (로우프로파일 또는 AIO 권장)`,
      });
    }
  }
  return notices;
}

function psuNotices(selection: BuildSelection, notices: CompatibilityNotice[], caseId: CaseId): void {
  const psu = getCatalogItem(selection.psu);
  if (!psu) return;
  const wattage = psu.specs.wattage ?? 0;
  const ff = psu.formFactor ?? 'SFX';
  const caseDef = getCaseDefinition(caseId);
  const supported = caseDef.summary.psuFormFactors;
  const mountInterface = psu.mountInterface ?? deriveMountInterface('psu', ff);
  const accepted = caseDef.summary.psuInterfaces;
  if (accepted && accepted.length > 0 && !accepted.includes(mountInterface)) {
    // Mechanical Datum Contract v2: no `socket_psu_*` of this case accepts the part's interface -> it is not mounted.
    notices.push({
      level: 'warn',
      message: `${ff} 파워(${mountInterface})는 ${caseDef.name}의 PSU 소켓(${accepted.join(', ')})과 인터페이스가 맞지 않아 장착되지 않습니다`,
    });
  } else if (ff === 'ATX' && (psu.specs.lengthMm ?? 0) > (getSeedCase(caseId).specs?.maxAtxPsuLengthMm ?? Infinity)) {
    notices.push({ level: 'warn', message: 'ATX 파워 길이 초과' });
  } else if (!supported.includes(ff)) {
    notices.push({
      level: 'warn',
      message: `${ff} 파워는 ${caseDef.name} 미지원 (지원: ${supported.join(', ')})`,
    });
  } else {
    notices.push({ level: 'ok', message: `${ff} 파워 장착 가능 (${wattage ? `${wattage}W` : '용량 미상'})` });
  }
  const gpu = getCatalogItem(selection.gpu);
  if (gpu?.recommendedPsuW && wattage && wattage < gpu.recommendedPsuW) {
    notices.push({
      level: 'warn',
      message: `파워 ${wattage}W < ${gpu.name.replace(' ★', '')} 권장 ${gpu.recommendedPsuW}W`,
    });
  }
}

function aioRadiatorNotices(
  selection: BuildSelection,
  notices: CompatibilityNotice[],
  caseId: CaseId
): void {
  const cooler = getCatalogItem(selection.cooler);
  if (!cooler || (cooler.coolerStyle ?? cooler.specs.coolerStyle) !== 'aio') return;

  const caseDef = getCaseDefinition(caseId);
  const supported = caseDef.summary.radSupportMm ?? [];
  const atmos = cooler.radiatorGlbUrl?.includes('Atmos240');
  const profile = getCaseProfile(caseId);
  const atmosOverride = atmos ? profile.getAtmosRadiatorOverride() : null;
  const splitFans = atmosOverride?.splitFans ?? false;
  const customSide = atmosOverride?.customSide ?? false;
  const maxStack = atmosOverride?.maxStackMm ?? caseDef.summary.maxRadiatorStackMm;
  const radSize =
    cooler.specs.radiatorSizeMm != null ? Math.round(cooler.specs.radiatorSizeMm) : null;
  const radThk = cooler.specs.radiatorThicknessMm ?? 27;
  const radNote = cooler.specs.radiatorThicknessMm == null ? '가정 27' : `${radThk}`;

  if (radSize === null) {
    const supStr = supported.length > 0 ? supported.map((r) => `${r}mm`).join('/') : '케이스 사양';
    notices.push({
      level: 'info',
      message: `AIO 라디에이터 규격 스펙 미상 (${caseDef.name} 지원: ${supStr} 확인 필요)`,
    });
  } else if (customSide) {
    notices.push({
      level: 'warn',
      message: 'LP-P8 기본 상단은 120mm 전용입니다. 240mm 구성은 측면 레일과 SFX 브래킷 위치 변경이 필요합니다.',
    });
  } else if (supported.length > 0 && !supported.includes(radSize)) {
    notices.push({
      level: 'warn',
      message: `${radSize}mm 라디에이터는 ${caseDef.name}에서 미지원 (지원: ${supported.map((r) => `${r}mm`).join('/')})`,
    });
  } else if (supported.length > 0) {
    notices.push({
      level: 'ok',
      message: `${radSize}mm 라디에이터 ${caseDef.name} 장착 규격 일치`,
    });
  }

  const topFan = getCatalogItem(selection.fan_top);
  if (splitFans) notices.push({
    level: 'warn',
    message: 'T1 역방향 장착은 보드 쪽 12mm 슬림 팬과 전원 쪽 25mm 팬이 필요합니다. 기본 팬 두 개는 장착할 수 없습니다.',
  });
  const fanThk = cooler.specs.fanThicknessMm ?? (splitFans ? 12 : topFan
    ? topFan.specs.fanThicknessMm ?? topFan.specs.heightMm ?? 25
    : profile.defaultAioFanThicknessMm);
  if (radSize !== null && topFan?.specs.fanSizeMm) {
    const expectedFan = radSize === 140 || radSize === 280 || radSize === 420 ? 140 : 120;
    if (Math.round(topFan.specs.fanSizeMm) !== expectedFan) {
      notices.push({
        level: 'warn',
        message: `${radSize}mm 라디에이터에는 ${expectedFan}mm 팬이 필요합니다 (현재 선택: ${topFan.specs.fanSizeMm}mm)`,
      });
    }
  }

  if (maxStack != null) {
    const total = radThk + fanThk;
    if (total > maxStack) {
      const hint =
        fanThk > 15
          ? '15mm 슬림 팬(NF-A12x15 등) 또는 20mm 슬림 라디에이터 권장'
          : '20mm 초슬림 라디에이터(TX240 등) 필요';
      notices.push({
        level: 'warn',
        message: `AIO 라디+팬 총 두께 ${Number((total - maxStack).toFixed(1))}mm 초과 (라디 ${radNote}mm + 팬 ${fanThk}mm = ${total}mm > ${caseDef.name} 한도 ${maxStack}mm - ${hint})`,
      });
    } else {
      notices.push({
        level: 'ok',
        message: `AIO 라디+팬 스택 여유 ${Number((maxStack - total).toFixed(1))}mm (${radNote}+${fanThk} / ${maxStack}mm)`,
      });
    }
  }
}

/** Checks every GPU limit on its own, so one violation never hides another. Mirrors `evaluate()` on the server. */
function gpuFitNotices(gpu: HardwareCatalogItem, selection: BuildSelection, caseId: CaseId): CompatibilityNotice[] {
  const limits = getCaseDefinition(caseId).summary;
  const specs = getSeedCase(caseId).specs;
  const { lengthMm, heightMm: thicknessMm, widthMm: height = 0, slots } = gpu.specs;
  const round = (mm: number) => Number(mm.toFixed(2));
  const violations: string[] = [];

  const maxHeight = (selection.fan_top && specs?.maxGpuHeightWithTopFanMm) || specs?.maxGpuHeightMm;
  if (maxHeight && height > maxHeight) violations.push(`GPU 높이 ${height}mm > ${maxHeight}mm`);

  const atx = getCatalogItem(selection.psu)?.formFactor === 'ATX';
  const maxLength = (atx && specs?.maxGpuLengthWithAtxMm) || limits.maxGpuLengthMm;
  if (lengthMm && maxLength > 0 && lengthMm > maxLength) {
    violations.push(`GPU 길이 ${round(lengthMm - maxLength)}mm 초과 (지원 ${maxLength}mm / 선택 ${lengthMm}mm)`);
  }

  let maxThickness = limits.maxGpuThicknessMm;
  if (maxThickness && specs?.combinedCoolerGpuMm) {
    const coolerHeight = getCatalogItem(selection.cooler)?.specs.heightMm ?? 0;
    maxThickness = Math.min(maxThickness, specs.combinedCoolerGpuMm - coolerHeight);
    if (specs.tallGpuThresholdMm != null && height >= specs.tallGpuThresholdMm) {
      maxThickness -= specs.tallGpuPenaltyMm ?? 0;
    }
  }
  if (thicknessMm && maxThickness != null && thicknessMm > maxThickness) {
    violations.push(`GPU 두께 ${thicknessMm}mm > ${round(maxThickness)}mm`);
  }
  if (slots && limits.maxGpuSlots > 0 && slots > limits.maxGpuSlots) {
    violations.push(`GPU 두께 ${slots}슬롯 (권장 최대 ${limits.maxGpuSlots}슬롯)`);
  }

  if (violations.length) return violations.map((message) => ({ level: 'warn', message }));
  if (!lengthMm || maxLength <= 0) return [];
  return [{ level: 'ok', message: `GPU 길이 여유 ${round(maxLength - lengthMm)}mm (${lengthMm} / ${maxLength}mm)` }];
}

function evaluateDirect(selection: BuildSelection, caseId: CaseId): CompatibilityNotice[] {
  const limits = getCaseDefinition(caseId).summary;
  const notices: CompatibilityNotice[] = [];

  const cooler = getCatalogItem(selection.cooler);
  const isAio = Boolean(cooler && (cooler.coolerStyle ?? cooler.specs.coolerStyle) === 'aio');
  if (cooler?.specs.heightMm && limits.maxCoolerHeightMm > 0) {
    const diff = Number((limits.maxCoolerHeightMm - cooler.specs.heightMm).toFixed(2));
    const prefix = isAio ? 'AIO 펌프 높이' : 'CPU 쿨러';
    if (diff < 0) {
      notices.push({
        level: 'warn',
        message: `${prefix} ${Math.abs(diff)}mm 초과 (지원 ${limits.maxCoolerHeightMm}mm / 선택 ${cooler.specs.heightMm}mm)`,
      });
    } else {
      notices.push({
        level: 'ok',
        message: `${prefix} 여유 ${diff}mm (${cooler.specs.heightMm} / ${limits.maxCoolerHeightMm}mm)`,
      });
    }
  } else if (isAio) {
    notices.push({
      level: 'info',
      message: `AIO 펌프 높이 스펙 미상 (3D는 52mm 가정, 지원 ${limits.maxCoolerHeightMm}mm 확인 필요)`,
    });
  }
  aioRadiatorNotices(selection, notices, caseId);

  const gpu = getCatalogItem(selection.gpu);
  const profile = getCaseProfile(caseId);
  const topFan = getCatalogItem(selection.fan_top);
  const rearFan = getCatalogItem(selection.fan_rear);
  const caseNoticeCtx = {
    ridgeStockFansFit: () => ridgeStockFansFit(gpu, false),
    topFanSizeMm: topFan?.specs.fanSizeMm ?? null,
    rearFanId: rearFan?.id ?? null,
  };
  notices.push(...profile.getPreGpuCompatibilityNotices(caseNoticeCtx));
  if (gpu) notices.push(...gpuFitNotices(gpu, selection, caseId));

  psuNotices(selection, notices, caseId);

  notices.push(...profile.getPostPsuCompatibilityNotices(caseNoticeCtx));

  if (notices.length === 0) {
    notices.push({
      level: 'info',
      message: '부품을 선택하면 위키 스펙 기준 참고 호환성이 표시됩니다.',
    });
  }
  return notices;
}

function evaluateT1(selection: BuildSelection, mode: SpineSlotMode): CompatibilityNotice[] {
  const notices: CompatibilityNotice[] = [];
  const limits = getCaseSpineLimits('formd-t1', mode);
  const L = FORMD_T1_LIMITS;

  notices.push({
    level: 'info',
    message: `스파인 ${limits.label}: GPU 두께 ≤${limits.maxGpuThicknessMm}mm / 쿨러 ≤${limits.maxCoolerHeightMm}mm / 램 ≤${limits.maxRamHeightMm}mm (추정)`,
  });

  const gpu = getCatalogItem(selection.gpu);
  if (gpu) {
    const thickness = gpuThicknessMm(gpu);
    if (gpu.specs.lengthMm && gpu.specs.lengthMm > L.maxGpuLengthMm) {
      notices.push({
        level: 'warn',
        message: `GPU 길이 ${gpu.specs.lengthMm - L.maxGpuLengthMm}mm 초과 (지원 약 ${L.maxGpuLengthMm}mm / 선택 ${gpu.specs.lengthMm}mm)`,
      });
    } else if (gpu.specs.lengthMm) {
      notices.push({
        level: 'ok',
        message: `GPU 길이 여유 ${L.maxGpuLengthMm - gpu.specs.lengthMm}mm (${gpu.specs.lengthMm} / ${L.maxGpuLengthMm}mm)`,
      });
    }
    if (gpu.specs.widthMm && gpu.specs.widthMm > L.maxGpuHeightMm) {
      notices.push({
        level: 'warn',
        message: `GPU 높이(카드 폭) ${gpu.specs.widthMm}mm > 약 ${L.maxGpuHeightMm}mm 내부 여유`,
      });
    }
    if (thickness !== undefined) {
      if (thickness > limits.maxGpuThicknessMm) {
        const fit = spineModesWhere((l) => thickness <= l.maxGpuThicknessMm);
        notices.push({
          level: 'warn',
          message: `GPU 두께 ${thickness}mm > 스파인 ${limits.label} 한도 ${limits.maxGpuThicknessMm}mm`,
        });
        notices.push({ level: 'info', message: spineSuggestion(fit, 'GPU') });
      } else {
        notices.push({
          level: 'ok',
          message: `GPU 두께 여유 ${(limits.maxGpuThicknessMm - thickness).toFixed(1)}mm (${thickness} / ${limits.maxGpuThicknessMm}mm)`,
        });
      }
    }
  }

  const cooler = getCatalogItem(selection.cooler);
  const isAio = Boolean(cooler && (cooler.coolerStyle ?? cooler.specs.coolerStyle) === 'aio');
  if (cooler?.specs.heightMm) {
    const h = cooler.specs.heightMm;
    const prefix = isAio ? 'AIO 펌프 높이' : 'CPU 쿨러 높이';
    if (h > limits.maxCoolerHeightMm) {
      const fit = spineModesWhere((l) => h <= l.maxCoolerHeightMm);
      notices.push({
        level: 'warn',
        message: `${prefix} ${h}mm > 스파인 ${limits.label} 한도 ${limits.maxCoolerHeightMm}mm (P04 측판 간섭)`,
      });
      notices.push({ level: 'info', message: spineSuggestion(fit, isAio ? 'AIO 펌프' : 'CPU 쿨러') });
    } else {
      notices.push({
        level: 'ok',
        message: `${isAio ? 'AIO 펌프' : 'CPU 쿨러'} 여유 ${Number((limits.maxCoolerHeightMm - h).toFixed(2))}mm (${h} / ${limits.maxCoolerHeightMm}mm)`,
      });
    }
    if ((cooler.coolerStyle ?? cooler.specs.coolerStyle) === 'tower' && h > 100) {
      notices.push({ level: 'warn', message: '타워형 쿨러는 T1 측판 사이 공간에 장착 불가 (로우프로파일/AIO만 가능)' });
    }
  } else if (isAio) {
    notices.push({
      level: 'info',
      message: `AIO 펌프 높이 스펙 미상 (3D는 52mm 가정, 스파인 ${limits.label} 한도 ${limits.maxCoolerHeightMm}mm 확인 필요)`,
    });
  }
  aioRadiatorNotices(selection, notices, 'formd-t1');

  const ram = getCatalogItem(selection.ram);
  if (ram?.specs.heightMm) {
    const h = ram.specs.heightMm;
    if (h > limits.maxRamHeightMm) {
      const fit = spineModesWhere((l) => h <= l.maxRamHeightMm);
      notices.push({
        level: 'warn',
        message: `램 높이 ${h}mm > 스파인 ${limits.label} 한도 ${limits.maxRamHeightMm}mm`,
      });
      notices.push({ level: 'info', message: spineSuggestion(fit, '램') });
    } else {
      notices.push({ level: 'ok', message: `램 높이 여유 ${limits.maxRamHeightMm - h}mm (${h}mm)` });
    }
  }

  // The two spine-dependent constraints pull in opposite directions: report a joint suggestion
  if (gpu && cooler) {
    const gt = gpuThicknessMm(gpu);
    const ch = cooler.specs.heightMm;
    if (gt !== undefined && ch !== undefined) {
      const joint = spineModesWhere(
        (l) => gt <= l.maxGpuThicknessMm && ch <= l.maxCoolerHeightMm
      );
      const hereOk = gt <= limits.maxGpuThicknessMm && ch <= limits.maxCoolerHeightMm;
      if (!hereOk) {
        notices.push({ level: 'info', message: spineSuggestion(joint, 'GPU+쿨러 동시') });
      }
    }
  }

  psuNotices(selection, notices, 'formd-t1');

  const topFan = getCatalogItem(selection.fan_top);
  if (topFan) {
    const size = topFan.specs.fanSizeMm ?? 120;
    const thk = topFan.specs.heightMm ?? 25;
    if (size > L.maxTopFanSizeMm) {
      notices.push({ level: 'warn', message: `하단 듀얼 팬 레일은 120mm 기준 (선택 ${size}mm는 겹침)` });
    }
    if (thk > L.maxTopFanThicknessMm) {
      notices.push({ level: 'warn', message: `하단 팬 두께 ${thk}mm > 레일 여유 ${L.maxTopFanThicknessMm}mm (하판 간섭)` });
    }
  }

  if (selection.fan_rear) {
    notices.push({ level: 'info', message: 'T1은 후면 팬 소켓이 없어 후면 팬 선택은 3D에 표시되지 않습니다.' });
  }

  return notices;
}
