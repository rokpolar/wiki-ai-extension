import { getCaseProfile } from '../domain/caseProfiles';
import { getSeedCase } from '../domain/caseRegistry';
import { getCatalogItem } from '../domain/hardwareCatalog';
import type {
  AirflowConfig,
  BuildSelection,
  CaseId,
  FanZoneId,
  HardwareCatalogItem,
  SocketId,
} from '../domain/types';

export type GpuThermalRole = 'flow-through' | 'open-air' | 'none';
export type CoolerThermalRole = 'tower' | 'top-down' | 'aio' | 'none';
export type PressureState = 'positive' | 'negative' | 'balanced' | 'passive';

export interface AirflowDiagnostic {
  level: 'ok' | 'info' | 'warn';
  title: string;
  detail: string;
}

export interface FanRoleSummary {
  key: 'system' | 'gpu' | 'cooler' | 'psu';
  label: string;
  roleText: string;
  badgeTone: 'cool' | 'warm' | 'neutral' | 'warn';
}

export interface AirflowAnalysis {
  intakeCfm: number;
  exhaustCfm: number;
  pressureState: PressureState;
  pressureLabel: string;
  gpuRole: GpuThermalRole;
  coolerRole: CoolerThermalRole;
  hasPsuLoop: boolean;
  /** True when tower cooler (exhausting toward -Z) directly collides with rear intake (+Z) */
  hasTowerRearCollision: boolean;
  /** True when top intake is immediately pulled out by rear exhaust before reaching CPU/GPU */
  hasShortCircuit: boolean;
  roles: FanRoleSummary[];
  diagnostics: AirflowDiagnostic[];
}

/** A fan actually mounted on a specific case socket, with its resolved per-slot direction. */
export interface ResolvedFanMount {
  socketId: SocketId;
  zone: FanZoneId;
  partId: string;
  direction: 'intake' | 'exhaust';
}

const FAN_ZONE_ORDER: readonly FanZoneId[] = ['front', 'bottom', 'side', 'top', 'rear'];
const FAN_ZONE_LABEL: Readonly<Record<FanZoneId, string>> = {
  front: '전면',
  bottom: '하단',
  side: '측면',
  top: '상단',
  rear: '후면',
};

/** e.g. "팬 5개 / 전면 흡기 2 / 상단 배기 2 / 후면 배기 1" */
function describeMountedFans(fans: readonly ResolvedFanMount[]): string {
  const parts: string[] = [];
  for (const zone of FAN_ZONE_ORDER) {
    const inZone = fans.filter((fan) => fan.zone === zone);
    if (inZone.length === 0) continue;
    const intake = inZone.filter((fan) => fan.direction === 'intake').length;
    const exhaust = inZone.length - intake;
    const dirs: string[] = [];
    if (intake > 0) dirs.push(`흡기 ${intake}`);
    if (exhaust > 0) dirs.push(`배기 ${exhaust}`);
    parts.push(`${FAN_ZONE_LABEL[zone]} ${dirs.join('/')}`);
  }
  return [`팬 ${fans.length}개`, ...parts].join(' / ');
}

/**
 * Estimates airflow in CFM for a single case fan at a given RPM.
 * Reference points at 1200 RPM: 140mm ≈ 52 CFM, 120mm ≈ 38 CFM, 92mm ≈ 21 CFM.
 * Slim (14~15mm) fans carry ~0.78x the volumetric flow of 25mm fans.
 */
function estimateFanCfm(
  item: HardwareCatalogItem | null,
  rpm: number,
  caseId: CaseId,
  overrideCount?: number
): number {
  if (!item) return 0;
  const sizeMm = item.specs.fanSizeMm ?? item.specs.widthMm ?? 120;
  const thicknessMm = item.specs.fanThicknessMm ?? item.specs.heightMm ?? 25;
  const chassis = getSeedCase(caseId);
  const mounts = item.category === 'fan_top'
    ? chassis.fanSupport?.top?.length ?? (chassis.layout === 'sandwich' ? 2 : undefined)
    : undefined;
  const count = overrideCount ?? mounts ?? item.fanCount ?? (item.id.includes('dual') ? 2 : 1);

  let baseAt1200 = 38;
  if (sizeMm >= 135) baseAt1200 = 52;
  else if (sizeMm <= 95) baseAt1200 = 21;

  const slimFactor = thicknessMm <= 16 ? 0.78 : 1.0;
  const rpmScale = Math.max(600, Math.min(2400, rpm)) / 1200;
  return Math.round(baseAt1200 * slimFactor * rpmScale * count);
}

function classifyGpuRole(gpu: HardwareCatalogItem | null): GpuThermalRole {
  if (!gpu) return 'none';
  if (gpu.id === 'rtx-5090-fe' || gpu.name.toLowerCase().includes('founders')) {
    return 'flow-through';
  }
  return 'open-air';
}

function classifyCoolerRole(cooler: HardwareCatalogItem | null): CoolerThermalRole {
  if (!cooler) return 'none';
  const style = cooler.coolerStyle ?? cooler.specs.coolerStyle;
  if (style === 'aio') return 'aio';
  if (style === 'tower') return 'tower';
  if (style === 'low-profile') return 'top-down';
  return (cooler.specs.heightMm ?? 60) >= 100 ? 'tower' : 'top-down';
}

/**
 * Evaluates all 4 SFF fan roles (system, GPU, CPU cooler, PSU), estimates CFM pressure balance,
 * and generates practical SFF airflow diagnostics (collisions, short-circuits, flow-through heat).
 */
export function analyzeAirflow(
  selection: BuildSelection,
  airflow: AirflowConfig,
  caseId: CaseId,
  /**
   * Optional per-socket fan mounts. When given, CFM and top/rear interaction checks use the actually
   * mounted fans and their individual directions instead of the `fan_top`/`fan_rear` selection.
   */
  resolvedFans?: readonly ResolvedFanMount[]
): AirflowAnalysis {
  const gpu = getCatalogItem(selection.gpu);
  const cooler = getCatalogItem(selection.cooler);
  const psu = getCatalogItem(selection.psu);
  const chassis = getSeedCase(caseId);
  const categories = chassis.supportedCategories;
  const profile = getCaseProfile(caseId);
  const rearFacingTower = profile.isRearFacingTower(chassis.supportedMotherboards);
  const topFan = categories.includes('fan_top') ? getCatalogItem(selection.fan_top) : null;
  const rearFan = categories.includes('fan_rear') ? getCatalogItem(selection.fan_rear) : null;

  const gpuRole = classifyGpuRole(gpu);
  const coolerRole = classifyCoolerRole(cooler);
  const isAio = coolerRole === 'aio';
  const aioRadSize = isAio ? Math.round(cooler?.specs.radiatorSizeMm ?? profile.defaultAioRadiatorSizeMm) : 0;
  const aioFanCount = isAio ? (aioRadSize >= 360 ? 3 : aioRadSize >= 240 ? 2 : 1) : undefined;
  const hasPsuLoop = Boolean(psu);

  const useResolved = resolvedFans !== undefined;
  // In resolved mode the AIO radiator keeps its own (built-in or selected) fans; standalone top fans are
  // counted per socket below, so the selection-level top fan is only used for the radiator itself.
  let topCfm = estimateFanCfm(useResolved && !isAio ? null : topFan, airflow.fanRpm, caseId, aioFanCount);
  if (isAio) {
    // When no separate top fan is chosen, use built-in AIO fans (15mm slim default on T1, 25mm on LP-P8).
    // Radiator fin core applies ~24% static-pressure impedance to all radiator-mounted fans (both chosen & built-in).
    if (topCfm === 0) {
      const defaultSlim = profile.defaultAioFanSlimFactor;
      const rpmScale = Math.max(600, Math.min(2400, airflow.fanRpm)) / 1200;
      topCfm = Math.round(38 * defaultSlim * rpmScale * (aioFanCount ?? 1));
    }
    topCfm = Math.round(topCfm * 0.76);
  }
  const rearCfm = useResolved ? 0 : estimateFanCfm(rearFan, airflow.fanRpm, caseId);

  let intakeCfm = 0;
  let exhaustCfm = 0;

  if (topCfm > 0) {
    if (airflow.top === 'intake') intakeCfm += topCfm;
    else exhaustCfm += topCfm;
  }
  if (rearCfm > 0) {
    if (airflow.rear === 'intake') intakeCfm += rearCfm;
    else exhaustCfm += rearCfm;
  }

  if (resolvedFans) {
    for (const fan of resolvedFans) {
      const cfm = estimateFanCfm(getCatalogItem(fan.partId), airflow.fanRpm, caseId, 1);
      if (fan.direction === 'intake') intakeCfm += cfm;
      else exhaustCfm += cfm;
    }
  }

  // Top/rear presence and direction: per-socket mounts when resolved, otherwise the zone-level selection.
  const hasMounted = (zone: FanZoneId, dir: 'intake' | 'exhaust'): boolean =>
    Boolean(resolvedFans?.some((fan) => fan.zone === zone && fan.direction === dir));
  const hasTopIntake = useResolved ? hasMounted('top', 'intake') : Boolean(topFan) && airflow.top === 'intake';
  const hasTopExhaust = useResolved ? hasMounted('top', 'exhaust') : Boolean(topFan) && airflow.top === 'exhaust';
  const hasRearIntake = useResolved ? hasMounted('rear', 'intake') : Boolean(rearFan) && airflow.rear === 'intake';
  const hasRearExhaust = useResolved ? hasMounted('rear', 'exhaust') : Boolean(rearFan) && airflow.rear === 'exhaust';
  const hasTopFan = useResolved ? Boolean(resolvedFans?.some((fan) => fan.zone === 'top')) : Boolean(topFan);
  const aioTopIntake = isAio && airflow.top === 'intake';
  const aioTopExhaust = isAio && airflow.top === 'exhaust';

  let pressureState: PressureState = 'passive';
  let pressureLabel = '팬 미장착 (자연 대류)';
  const totalCfm = intakeCfm + exhaustCfm;

  if (totalCfm > 0) {
    const diff = intakeCfm - exhaustCfm;
    const ratio = Math.abs(diff) / totalCfm;
    if (ratio < 0.16) {
      pressureState = 'balanced';
      pressureLabel = '균형 기압';
    } else if (diff > 0) {
      pressureState = 'positive';
      pressureLabel = '정압 (Positive)';
    } else {
      pressureState = 'negative';
      pressureLabel = '부압 (Negative)';
    }
  }

  const hasTowerRearCollision = rearFacingTower && coolerRole === 'tower' && hasRearIntake;

  const hasShortCircuit = rearFacingTower && (hasTopIntake || aioTopIntake) && hasRearExhaust;

  const diagnostics: AirflowDiagnostic[] = [];

  if (totalCfm === 0) {
    diagnostics.push({
      level: 'warn',
      title: '시스템 배기 팬 없음',
      detail: '케이스 시스템 팬이 없어 GPU/CPU 열기가 내부에 정체될 수 있습니다.',
    });
  } else if (exhaustCfm === 0) {
    diagnostics.push({
      level: 'warn',
      title: '배기 팬 부재 (열기 정체 주의)',
      detail: '모든 시스템 팬이 흡기로 설정되어 데워진 공기가 빠르게 빠져나가기 어렵습니다.',
    });
  }

  if (isAio) {
    if (airflow.top === 'exhaust') {
      diagnostics.push({
        level: 'ok',
        title: `AIO ${aioRadSize}mm 라디에이터 집중 배기`,
        detail:
          'CPU 발열이 수랭 루프를 통해 라디에이터에서 외부로 직접 배출되어 GPU, 메인보드 챔버 열간섭이 크게 줄어듭니다.',
      });
    } else {
      diagnostics.push({
        level: 'warn',
        title: `AIO ${aioRadSize}mm 라디에이터 흡기 (내부 온도 상승 주의)`,
        detail:
          '라디에이터를 통과해 데워진 공기가 케이스 내부로 유입됩니다. SFF 환경에서는 라디에이터 배기 구성을 권장합니다.',
      });
    }
    diagnostics.push({
      level: 'info',
      title: 'AIO 구성 시 VRM, RAM 주변 풍량 참고',
      detail:
        '워터블록은 공랭 탑다운 쿨러와 달리 보드 전원부 직풍이 없으므로 라디에이터 배기 기류를 꾸준히 유지하는 것이 좋습니다.',
    });
  }

  const caseDiagnostics = profile.getCaseSpecificAirflowDiagnostics({
    hasTopFan,
    isAio,
    airflowTop: airflow.top,
    gpuRole,
    coolerRole,
  });
  if (caseDiagnostics) {
    diagnostics.push(...caseDiagnostics);
  } else {
    // Direct layout
    if (hasTowerRearCollision) {
      diagnostics.push({
        level: 'warn',
        title: 'CPU 타워 쿨러 ↔ 후면 흡기 충돌',
        detail:
          '타워 쿨러 배기(-Z)와 후면 흡기(+Z)가 정면으로 부딪혀 난류가 발생합니다. 후면 배기를 권장합니다.',
      });
    }
    if (hasShortCircuit) {
      diagnostics.push({
        level: 'warn',
        title: '상단 흡기 → 후면 배기 단락 주의',
        detail:
          '상단으로 유입된 찬 공기가 CPU/GPU를 충분히 식히기 전에 후면 팬으로 바로 빠져나갈 수 있습니다.',
      });
    }
    if (gpuRole === 'flow-through') {
      if (hasTopExhaust || aioTopExhaust) {
        diagnostics.push({
          level: 'ok',
          title: 'RTX 5090 FE 플로우스루 연계 양호',
          detail:
            'GPU 상부로 관통 배출된 열기를 상단 배기 팬이 바로 끌어올려 배출하는 유리한 경로입니다.',
        });
      } else {
        diagnostics.push({
          level: 'warn',
          title: '플로우스루 GPU 상부 열기 정체 주의',
          detail:
            'RTX 5090 FE는 상부로 강한 열기를 배출합니다. 상단 팬을 배기(↑)로 두어 열기를 빼내는 것이 좋습니다.',
        });
      }
    }
    if (coolerRole === 'top-down') {
      diagnostics.push({
        level: 'info',
        title: '탑다운 CPU 쿨러 (방사 확산)',
        detail:
          '메인보드, VRM 방향으로 수직 분사 후 사방으로 퍼지므로 상단, 후면 배기 조합과 궁합이 좋습니다.',
      });
    } else if (coolerRole === 'tower' && hasRearExhaust) {
      diagnostics.push({
        level: 'ok',
        title: '타워 쿨러 → 후면 배기 직결',
        detail: 'CPU 타워 쿨러의 수평 송풍 방향과 후면 배기가 일치해 열기 배출 효율이 높습니다.',
      });
    }
  }

  const roles: FanRoleSummary[] = [
    {
      key: 'system',
      label: '시스템 팬',
      roleText: (() => {
        const base = totalCfm === 0 ? '미장착' : `${pressureLabel} (${intakeCfm}/${exhaustCfm} CFM)`;
        if (!resolvedFans || resolvedFans.length === 0) return base;
        return `${base} / ${describeMountedFans(resolvedFans)}`;
      })(),
      badgeTone:
        totalCfm === 0 || exhaustCfm === 0
          ? 'warn'
          : pressureState === 'negative'
            ? 'warm'
            : 'cool',
    },
    {
      key: 'gpu',
      label: 'GPU 쿨러',
      roleText:
        gpuRole === 'flow-through'
          ? '플로우스루 (수직 관통)'
          : gpuRole === 'open-air'
            ? '오픈에어 (측면 확산)'
            : '미장착',
      badgeTone: gpuRole === 'flow-through' ? 'warm' : 'neutral',
    },
    {
      key: 'cooler',
      label: 'CPU 쿨러',
      roleText:
        coolerRole === 'aio'
          ? airflow.top === 'exhaust'
            ? `AIO ${aioRadSize}mm (라디 집중 배기)`
            : `AIO ${aioRadSize}mm (라디 흡기)`
          : coolerRole === 'tower'
            ? hasTowerRearCollision
              ? '타워 (후면 충돌!)'
              : '타워 (수평 관통)'
            : coolerRole === 'top-down'
              ? '탑다운 (방사 확산)'
              : '미장착',
      badgeTone:
        hasTowerRearCollision || (coolerRole === 'aio' && airflow.top === 'intake')
          ? 'warn'
          : coolerRole === 'aio'
            ? 'warm'
            : coolerRole === 'none'
              ? 'neutral'
              : 'cool',
    },
    {
      key: 'psu',
      label: 'PSU 팬',
      roleText: hasPsuLoop ? '독립 흡배기 루프' : '미장착',
      badgeTone: 'neutral',
    },
  ];

  return {
    intakeCfm,
    exhaustCfm,
    pressureState,
    pressureLabel,
    gpuRole,
    coolerRole,
    hasPsuLoop,
    hasTowerRearCollision,
    hasShortCircuit,
    roles,
    diagnostics,
  };
}
