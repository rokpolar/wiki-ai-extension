/**
 * Polymorphic per-case behaviour. Replaces scattered `caseId === '...'` checks across the engine.
 *
 * Import rule: this module imports only types and THREE, so any engine module can depend on it
 * without creating a runtime cycle.
 */
import * as THREE from 'three';
import type { SocketFrame } from '../assembly/matingSystem';
import type { AirflowDiagnostic, CoolerThermalRole, GpuThermalRole } from '../simulation/airflowAnalyzer';
import type { AirflowConfig, CaseId, CompatibilityNotice, SpineSlotMode } from './types';

export interface AtmosRadiatorOverride {
  /** T1 reverse mount: board-side 12mm slim fan + PSU-side 25mm fan. */
  splitFans: boolean;
  /** LP-P8 custom side-rail 240mm mount. */
  customSide: boolean;
  maxStackMm?: number;
}

export interface CaseAirflowDiagnosticContext {
  hasTopFan: boolean;
  isAio: boolean;
  airflowTop: AirflowConfig['top'];
  gpuRole: GpuThermalRole;
  coolerRole: CoolerThermalRole;
}

export interface CaseCompatibilityNoticeContext {
  /** Lazily evaluates `ridgeStockFansFit(gpu, false)` (only Ridge needs it). */
  ridgeStockFansFit: () => boolean;
  topFanSizeMm?: number | null;
  rearFanId?: string | null;
}

export class CaseProfile {
  readonly usesInvertedTopAirflowArrows: boolean = false;
  readonly defaultAioRadiatorSizeMm: number = 120;
  readonly defaultAioFanSlimFactor: number = 1.0;
  readonly defaultAioFanThicknessMm: number = 25;
  readonly usesT1CompatibilityEvaluator: boolean = false;

  constructor(readonly id: CaseId | 'default') {}

  getRamClearanceMm(_mode: SpineSlotMode): number {
    return 60;
  }

  getPsuSocketLabel(): string {
    return '파워 (SFX)';
  }

  getTopFanLabel(): string {
    return '상단 팬';
  }

  classifyMaterialRoleOverride(_materialName: string): 'carbon' | null {
    return null;
  }

  augmentSocketFrames(_frames: Map<string, SocketFrame>): void {}

  isRearFacingTower(supportedMotherboards: readonly string[]): boolean {
    return supportedMotherboards.includes('ATX');
  }

  getAtmosRadiatorOverride(): AtmosRadiatorOverride | null {
    return null;
  }

  /** Case-specific diagnostics. `null` means the case has none and the generic direct-layout block applies. */
  getCaseSpecificAirflowDiagnostics(_ctx: CaseAirflowDiagnosticContext): AirflowDiagnostic[] | null {
    return null;
  }

  /** Notices emitted right before the generic GPU length/thickness checks. */
  getPreGpuCompatibilityNotices(_ctx: CaseCompatibilityNoticeContext): CompatibilityNotice[] {
    return [];
  }

  /** Notices emitted right after the PSU notices. */
  getPostPsuCompatibilityNotices(_ctx: CaseCompatibilityNoticeContext): CompatibilityNotice[] {
    return [];
  }
}

export class DefaultCaseProfile extends CaseProfile {
  constructor() {
    super('default');
  }
}

const T1_RAM_CLEARANCE_MM: Record<SpineSlotMode, number> = {
  2.0: 62,
  2.25: 57,
  2.5: 52,
  2.75: 47,
  3.0: 44,
  3.25: 42,
};

export class FormdT1Profile extends CaseProfile {
  override readonly usesInvertedTopAirflowArrows = true;
  override readonly defaultAioRadiatorSizeMm = 240;
  override readonly defaultAioFanSlimFactor = 0.78;
  override readonly defaultAioFanThicknessMm = 15;
  override readonly usesT1CompatibilityEvaluator = true;

  constructor() {
    super('formd-t1');
  }

  override getRamClearanceMm(mode: SpineSlotMode): number {
    return T1_RAM_CLEARANCE_MM[mode];
  }

  override getTopFanLabel(): string {
    return '하단 팬';
  }

  override classifyMaterialRoleOverride(materialName: string): 'carbon' | null {
    return materialName === 'Carbon' ? 'carbon' : null;
  }

  override getAtmosRadiatorOverride(): AtmosRadiatorOverride {
    return { splitFans: true, customSide: false, maxStackMm: 39.4 };
  }

  override getCaseSpecificAirflowDiagnostics(ctx: CaseAirflowDiagnosticContext): AirflowDiagnostic[] {
    const { hasTopFan, isAio, airflowTop, gpuRole, coolerRole } = ctx;
    const diagnostics: AirflowDiagnostic[] = [];
    if (hasTopFan && !isAio && airflowTop === 'exhaust') {
      diagnostics.push({
        level: 'ok',
        title: 'FormD T1 권장 부압 구성',
        detail:
          '하단 듀얼 팬 배기로 양측 메쉬에서 GPU, CPU 챔버로 차가운 외부 공기가 독립 유입됩니다.',
      });
    } else if ((hasTopFan || isAio) && airflowTop === 'intake') {
      diagnostics.push({
        level: 'info',
        title: '하단 흡기 (정압) 구성',
        detail:
          '바닥 틈새로 흡입 후 양측 메쉬로 배출됩니다. 하단 먼지 유입과 발 높이 여유를 확인하세요.',
      });
    }
    if (gpuRole === 'flow-through' && coolerRole !== 'none' && !isAio) {
      diagnostics.push({
        level: 'ok',
        title: '샌드위치 독립 챔버 분리',
        detail:
          '중앙 스파인이 GPU(플로우스루)와 CPU(탑다운) 열기를 분리해 상호 열간섭을 줄여줍니다.',
      });
    }
    return diagnostics;
  }
}

export class LpP8Profile extends CaseProfile {
  constructor() {
    super('lp-p8');
  }

  override augmentSocketFrames(frames: Map<string, SocketFrame>): void {
    frames.set('socket_gpu_vertical', {
      name: 'socket_gpu_vertical', mountInterface: 'gpu.vertical.v1', compatibleInterfaces: [],
      position: new THREE.Vector3(-.018, .009, -.082), quaternion: new THREE.Quaternion(),
      spineFactor: 0, extraTravel: [-.04, 0, 0],
    });
  }

  override isRearFacingTower(_supportedMotherboards: readonly string[]): boolean {
    return true;
  }

  override getAtmosRadiatorOverride(): AtmosRadiatorOverride {
    return { splitFans: false, customSide: true, maxStackMm: 62.2 };
  }

  override getPostPsuCompatibilityNotices(ctx: CaseCompatibilityNoticeContext): CompatibilityNotice[] {
    const notices: CompatibilityNotice[] = [];
    if (ctx.topFanSizeMm === 140) {
      notices.push({
        level: 'warn',
        message: '상단 140mm 팬은 Mini-ITX 상단 방열판/커넥터와 근접 간섭 가능 (120mm 권장)',
      });
    }
    if (ctx.rearFanId === 'dual-nf-a9x25') {
      notices.push({
        level: 'warn',
        message: '후면 상단 92×25mm 팬은 상판 및 상단 팬 레일(S04)과 간섭 가능 (단일 슬림 권장)',
      });
    }
    return notices;
  }
}

export class NcaseM2RoundProfile extends CaseProfile {
  constructor() {
    super('ncase-m2-round');
  }

  override getPsuSocketLabel(): string {
    return '파워 (전면 SFX)';
  }
}

export class FractalRidgeProfile extends CaseProfile {
  constructor() {
    super('fractal-design-ridge');
  }

  override getPreGpuCompatibilityNotices(ctx: CaseCompatibilityNoticeContext): CompatibilityNotice[] {
    return ctx.ridgeStockFansFit()
      ? []
      : [{ level: 'info', message: 'GPU 두께가 57mm를 넘어 측면 기본 팬 2개를 분리했습니다.' }];
  }
}

// ---- Registry ---------------------------------------------------------------------------------------------

const DEFAULT_PROFILE: CaseProfile = new DefaultCaseProfile();
const profiles = new Map<CaseId, CaseProfile>();

export function registerCaseProfile(caseId: CaseId, profile: CaseProfile): void {
  profiles.set(caseId, profile);
}

export function getCaseProfile(caseId: CaseId): CaseProfile {
  return profiles.get(caseId) ?? DEFAULT_PROFILE;
}

for (const profile of [new FormdT1Profile(), new LpP8Profile(), new NcaseM2RoundProfile(), new FractalRidgeProfile()]) {
  registerCaseProfile(profile.id as CaseId, profile);
}
