import { describe, expect, it } from 'vitest';
import type { SocketFrame } from '../../src/engine/assembly/matingSystem';
import {
  CaseProfile,
  DefaultCaseProfile,
  FormdT1Profile,
  FractalRidgeProfile,
  LpP8Profile,
  NcaseM2RoundProfile,
  getCaseProfile,
  registerCaseProfile,
  type CaseAirflowDiagnosticContext,
  type CaseCompatibilityNoticeContext,
} from '../../src/engine/domain/caseProfiles';
import type { BuildSelection, CaseId, CasePartInfo, SpineSlotMode, StudioConfig } from '../../src/engine/domain/types';
import { createStudioState, studioReducer, type StudioSessionState } from '../../src/state/studioStore';

const airflowCtx = (over: Partial<CaseAirflowDiagnosticContext> = {}): CaseAirflowDiagnosticContext => ({
  hasTopFan: false,
  isAio: false,
  airflowTop: 'exhaust',
  gpuRole: 'open-air',
  coolerRole: 'none',
  ...over,
});

const noticeCtx = (over: Partial<CaseCompatibilityNoticeContext> = {}): CaseCompatibilityNoticeContext => ({
  ridgeStockFansFit: () => true,
  topFanSizeMm: null,
  rearFanId: null,
  ...over,
});

describe('CaseProfile polymorphism', () => {
  describe('DefaultCaseProfile', () => {
    const p = new DefaultCaseProfile();

    it('exposes generic defaults', () => {
      expect(p.id).toBe('default');
      expect(p.getRamClearanceMm(2.5)).toBe(60);
      expect(p.getPsuSocketLabel()).toBe('파워 (SFX)');
      expect(p.getTopFanLabel()).toBe('상단 팬');
      expect(p.classifyMaterialRoleOverride('Carbon')).toBeNull();
      expect(p.usesInvertedTopAirflowArrows).toBe(false);
      expect(p.usesT1CompatibilityEvaluator).toBe(false);
      expect(p.defaultAioRadiatorSizeMm).toBe(120);
      expect(p.defaultAioFanSlimFactor).toBe(1.0);
      expect(p.defaultAioFanThicknessMm).toBe(25);
      expect(p.getAtmosRadiatorOverride()).toBeNull();
      expect(p.getCaseSpecificAirflowDiagnostics(airflowCtx({ hasTopFan: true }))).toBeNull();
      expect(p.getPreGpuCompatibilityNotices(noticeCtx())).toEqual([]);
      expect(p.getPostPsuCompatibilityNotices(noticeCtx({ topFanSizeMm: 140 }))).toEqual([]);
    });

    it('treats only ATX-supporting cases as rear-facing towers and leaves socket frames alone', () => {
      expect(p.isRearFacingTower(['ATX', 'Mini-ITX'])).toBe(true);
      expect(p.isRearFacingTower(['Mini-ITX'])).toBe(false);
      const frames = new Map<string, SocketFrame>();
      p.augmentSocketFrames(frames);
      expect(frames.size).toBe(0);
    });

    it('is the fallback for unregistered case ids', () => {
      expect(getCaseProfile('__unregistered__' as CaseId)).toBeInstanceOf(DefaultCaseProfile);
    });
  });

  describe('FormdT1Profile', () => {
    const p = new FormdT1Profile();

    it('is registered under formd-t1', () => {
      expect(getCaseProfile('formd-t1' as CaseId)).toBeInstanceOf(FormdT1Profile);
    });

    it.each<[SpineSlotMode, number]>([
      [2.0, 62], [2.25, 57], [2.5, 52], [2.75, 47], [3.0, 44], [3.25, 42],
    ])('RAM clearance at spine %s = %smm', (mode, mm) => {
      expect(p.getRamClearanceMm(mode)).toBe(mm);
    });

    it('overrides labels, materials, flags and AIO defaults', () => {
      expect(p.getTopFanLabel()).toBe('하단 팬');
      expect(p.getPsuSocketLabel()).toBe('파워 (SFX)');
      expect(p.classifyMaterialRoleOverride('Carbon')).toBe('carbon');
      expect(p.classifyMaterialRoleOverride('carbon')).toBeNull();
      expect(p.classifyMaterialRoleOverride('Aluminum')).toBeNull();
      expect(p.usesInvertedTopAirflowArrows).toBe(true);
      expect(p.usesT1CompatibilityEvaluator).toBe(true);
      expect(p.defaultAioRadiatorSizeMm).toBe(240);
      expect(p.defaultAioFanSlimFactor).toBe(0.78);
      expect(p.defaultAioFanThicknessMm).toBe(15);
    });

    it('returns split-fan Atmos override with 39.4mm stack', () => {
      expect(p.getAtmosRadiatorOverride()).toEqual({ splitFans: true, customSide: false, maxStackMm: 39.4 });
    });

    it('reports recommended negative-pressure layout for air-cooled bottom exhaust', () => {
      const d = p.getCaseSpecificAirflowDiagnostics(airflowCtx({ hasTopFan: true, airflowTop: 'exhaust' }));
      expect(d).toHaveLength(1);
      expect(d[0]).toMatchObject({ level: 'ok', title: 'FormD T1 권장 부압 구성' });
    });

    it('does not report negative pressure for AIO exhaust', () => {
      const d = p.getCaseSpecificAirflowDiagnostics(airflowCtx({ hasTopFan: true, isAio: true, airflowTop: 'exhaust' }));
      expect(d).toEqual([]);
    });

    it('reports positive-pressure info for bottom intake (fan or AIO)', () => {
      for (const over of [{ hasTopFan: true }, { isAio: true }]) {
        const d = p.getCaseSpecificAirflowDiagnostics(airflowCtx({ ...over, airflowTop: 'intake' }));
        expect(d).toEqual([expect.objectContaining({ level: 'info', title: '하단 흡기 (정압) 구성' })]);
      }
    });

    it('adds sandwich chamber diagnostic for flow-through GPU with an air cooler', () => {
      const d = p.getCaseSpecificAirflowDiagnostics(
        airflowCtx({ hasTopFan: true, gpuRole: 'flow-through', coolerRole: 'top-down' }),
      );
      expect(d.map((x) => x.title)).toEqual(['FormD T1 권장 부압 구성', '샌드위치 독립 챔버 분리']);
      expect(
        p.getCaseSpecificAirflowDiagnostics(airflowCtx({ gpuRole: 'flow-through', coolerRole: 'none' })),
      ).toEqual([]);
    });
  });

  describe('LpP8Profile', () => {
    const p = new LpP8Profile();

    it('is registered under lp-p8', () => {
      expect(getCaseProfile('lp-p8' as CaseId)).toBeInstanceOf(LpP8Profile);
    });

    it('adds the vertical GPU socket frame', () => {
      const frames = new Map<string, SocketFrame>();
      p.augmentSocketFrames(frames);
      const f = frames.get('socket_gpu_vertical');
      expect(f).toBeDefined();
      expect(f!.mountInterface).toBe('gpu.vertical.v1');
      expect(f!.position.toArray()).toEqual([-0.018, 0.009, -0.082]);
      expect(f!.extraTravel).toEqual([-0.04, 0, 0]);
    });

    it('is always a rear-facing tower', () => {
      expect(p.isRearFacingTower([])).toBe(true);
    });

    it('returns custom-side Atmos override with 62.2mm stack', () => {
      expect(p.getAtmosRadiatorOverride()).toEqual({ splitFans: false, customSide: true, maxStackMm: 62.2 });
    });

    it('emits post-PSU notices for 140mm top fan and dual 92mm rear fan', () => {
      expect(p.getPostPsuCompatibilityNotices(noticeCtx())).toEqual([]);
      expect(p.getPostPsuCompatibilityNotices(noticeCtx({ topFanSizeMm: 120 }))).toEqual([]);
      const both = p.getPostPsuCompatibilityNotices(noticeCtx({ topFanSizeMm: 140, rearFanId: 'dual-nf-a9x25' }));
      expect(both).toHaveLength(2);
      expect(both.every((n) => n.level === 'warn')).toBe(true);
      expect(both[0].message).toContain('140mm');
      expect(both[1].message).toContain('92×25mm');
    });

    it('keeps the generic airflow fallback', () => {
      expect(p.getCaseSpecificAirflowDiagnostics(airflowCtx())).toBeNull();
    });
  });

  describe('NcaseM2RoundProfile', () => {
    it('labels the PSU socket as front SFX', () => {
      const p = getCaseProfile('ncase-m2-round' as CaseId);
      expect(p).toBeInstanceOf(NcaseM2RoundProfile);
      expect(p.getPsuSocketLabel()).toBe('파워 (전면 SFX)');
      expect(p.getRamClearanceMm(2.0)).toBe(60);
    });
  });

  describe('FractalRidgeProfile', () => {
    const p = new FractalRidgeProfile();

    it('is registered under fractal-design-ridge', () => {
      expect(getCaseProfile('fractal-design-ridge' as CaseId)).toBeInstanceOf(FractalRidgeProfile);
    });

    it('emits pre-GPU info only when stock fans do not fit', () => {
      expect(p.getPreGpuCompatibilityNotices(noticeCtx({ ridgeStockFansFit: () => true }))).toEqual([]);
      const notices = p.getPreGpuCompatibilityNotices(noticeCtx({ ridgeStockFansFit: () => false }));
      expect(notices).toEqual([{ level: 'info', message: expect.stringContaining('57mm') }]);
    });

    it('evaluates ridgeStockFansFit lazily (only Ridge calls it)', () => {
      let calls = 0;
      const ctx = noticeCtx({ ridgeStockFansFit: () => (calls++, true) });
      new DefaultCaseProfile().getPreGpuCompatibilityNotices(ctx);
      new FormdT1Profile().getPreGpuCompatibilityNotices(ctx);
      expect(calls).toBe(0);
      p.getPreGpuCompatibilityNotices(ctx);
      expect(calls).toBe(1);
    });
  });

  describe('registerCaseProfile', () => {
    it('allows registering a custom subclass and restoring the fallback', () => {
      const id = '__test-synthetic-case__' as CaseId;
      const fallback = getCaseProfile(id);
      expect(fallback).toBeInstanceOf(DefaultCaseProfile);

      class SyntheticProfile extends CaseProfile {
        constructor() {
          super(id);
        }
        override getRamClearanceMm(): number {
          return 33;
        }
        override getTopFanLabel(): string {
          return 'synthetic';
        }
      }
      const custom = new SyntheticProfile();
      try {
        registerCaseProfile(id, custom);
        const got = getCaseProfile(id);
        expect(got).toBe(custom);
        expect(got.getRamClearanceMm(2.0)).toBe(33);
        expect(got.getTopFanLabel()).toBe('synthetic');
        expect(got.getPsuSocketLabel()).toBe('파워 (SFX)');
        // Other registrations untouched.
        expect(getCaseProfile('formd-t1' as CaseId)).toBeInstanceOf(FormdT1Profile);
      } finally {
        registerCaseProfile(id, fallback);
      }
      expect(getCaseProfile(id)).toBe(fallback);
    });
  });
});

// ---------------------------------------------------------------------------------------------------------

const config = { caseId: 'formd-t1' } as unknown as StudioConfig;
const selection = { gpu: null } as unknown as BuildSelection;
const base = (over: Partial<StudioSessionState> = {}) => createStudioState({ config, selection, ...over });

describe('createStudioState', () => {
  it('fills defaults', () => {
    expect(base()).toEqual({
      config,
      selection,
      filterTemplate: null,
      primaryWarnings: [],
      showParticles: false,
      galleryOpen: false,
      sandboxOpen: false,
      mobileDrawer: 'none',
      leftSidebarCollapsed: false,
      rightSidebarCollapsed: false,
      selectedPart: null,
      loading: true,
      contextLost: false,
      error: null,
    });
  });

  it('applies partial overrides and keeps references', () => {
    const s = base({ loading: false, mobileDrawer: 'parts', error: 'boom' });
    expect(s.loading).toBe(false);
    expect(s.mobileDrawer).toBe('parts');
    expect(s.error).toBe('boom');
    expect(s.config).toBe(config);
    expect(s.selection).toBe(selection);
    expect(s.galleryOpen).toBe(false);
  });

  it('returns fresh primaryWarnings arrays per call', () => {
    expect(base().primaryWarnings).not.toBe(base().primaryWarnings);
  });
});

describe('studioReducer', () => {
  it('sets config by value and by functional updater', () => {
    const s0 = base();
    const nextCfg = { caseId: 'lp-p8' } as unknown as StudioConfig;
    const s1 = studioReducer(s0, { type: 'set', key: 'config', value: nextCfg });
    expect(s1.config).toBe(nextCfg);
    expect(s0.config).toBe(config);
    const s2 = studioReducer(s1, {
      type: 'set',
      key: 'config',
      value: (prev) => ({ ...prev, caseId: 'ncase-m2-round' } as StudioConfig),
    });
    expect((s2.config as unknown as { caseId: string }).caseId).toBe('ncase-m2-round');
    expect(s2.selection).toBe(s1.selection);
  });

  it('sets selection by functional updater receiving previous value', () => {
    const s0 = base();
    let seen: BuildSelection | undefined;
    const s1 = studioReducer(s0, {
      type: 'set',
      key: 'selection',
      value: (prev) => {
        seen = prev;
        return { ...prev, gpu: 'rtx' } as unknown as BuildSelection;
      },
    });
    expect(seen).toBe(selection);
    expect((s1.selection as unknown as { gpu: string }).gpu).toBe('rtx');
  });

  it('returns the same reference for no-op set (value or updater)', () => {
    const s0 = base();
    expect(studioReducer(s0, { type: 'set', key: 'config', value: config })).toBe(s0);
    expect(studioReducer(s0, { type: 'set', key: 'selection', value: (p) => p })).toBe(s0);
    expect(studioReducer(s0, { type: 'set', key: 'loading', value: true })).toBe(s0);
    expect(studioReducer(s0, { type: 'set', key: 'error', value: null })).toBe(s0);
    expect(studioReducer(s0, { type: 'set', key: 'showParticles', value: false })).toBe(s0);
  });

  it('handles loading / contextLost / error', () => {
    let s = base();
    s = studioReducer(s, { type: 'set', key: 'loading', value: false });
    expect(s.loading).toBe(false);
    s = studioReducer(s, { type: 'set', key: 'contextLost', value: true });
    expect(s.contextLost).toBe(true);
    s = studioReducer(s, { type: 'set', key: 'error', value: 'WebGL failed' });
    expect(s.error).toBe('WebGL failed');
    s = studioReducer(s, { type: 'set', key: 'error', value: null });
    expect(s.error).toBeNull();
  });

  it('handles selectedPart, primaryWarnings and showParticles', () => {
    const part = { name: 'panel' } as unknown as CasePartInfo;
    let s = base();
    s = studioReducer(s, { type: 'set', key: 'selectedPart', value: part });
    expect(s.selectedPart).toBe(part);
    s = studioReducer(s, { type: 'set', key: 'primaryWarnings', value: ['a'] });
    s = studioReducer(s, { type: 'set', key: 'primaryWarnings', value: (w) => [...w, 'b'] });
    expect(s.primaryWarnings).toEqual(['a', 'b']);
    s = studioReducer(s, { type: 'set', key: 'showParticles', value: (v) => !v });
    expect(s.showParticles).toBe(true);
    s = studioReducer(s, { type: 'set', key: 'selectedPart', value: null });
    expect(s.selectedPart).toBeNull();
  });

  it('patchConfig merges into config', () => {
    const s0 = base();
    const s1 = studioReducer(s0, { type: 'patchConfig', patch: { caseId: 'lp-p8' } as Partial<StudioConfig> });
    expect(s1.config).not.toBe(s0.config);
    expect(s1.config).toEqual({ caseId: 'lp-p8' });
  });

  it('setMobileDrawer changes drawer and is a no-op when unchanged', () => {
    const s0 = base();
    expect(studioReducer(s0, { type: 'setMobileDrawer', drawer: 'none' })).toBe(s0);
    const s1 = studioReducer(s0, { type: 'setMobileDrawer', drawer: 'studio' });
    expect(s1.mobileDrawer).toBe('studio');
    expect(studioReducer(s1, { type: 'setMobileDrawer', drawer: 'studio' })).toBe(s1);
  });

  it('toggleSidebar flips the correct side', () => {
    const s0 = base();
    const s1 = studioReducer(s0, { type: 'toggleSidebar', side: 'left' });
    expect(s1.leftSidebarCollapsed).toBe(true);
    expect(s1.rightSidebarCollapsed).toBe(false);
    const s2 = studioReducer(s1, { type: 'toggleSidebar', side: 'right' });
    expect(s2.rightSidebarCollapsed).toBe(true);
    expect(studioReducer(s2, { type: 'toggleSidebar', side: 'left' }).leftSidebarCollapsed).toBe(false);
  });

  it('collapseSidebar collapses and is a no-op when already collapsed', () => {
    const s0 = base();
    const s1 = studioReducer(s0, { type: 'collapseSidebar', side: 'right' });
    expect(s1.rightSidebarCollapsed).toBe(true);
    expect(s1.leftSidebarCollapsed).toBe(false);
    expect(studioReducer(s1, { type: 'collapseSidebar', side: 'right' })).toBe(s1);
  });

  it('opens and closes gallery and sandbox', () => {
    let s = base();
    s = studioReducer(s, { type: 'openGallery' });
    expect(s.galleryOpen).toBe(true);
    s = studioReducer(s, { type: 'openSandbox' });
    expect(s.sandboxOpen).toBe(true);
    s = studioReducer(s, { type: 'closeGallery' });
    expect(s.galleryOpen).toBe(false);
    expect(s.sandboxOpen).toBe(true);
    s = studioReducer(s, { type: 'closeSandbox' });
    expect(s.sandboxOpen).toBe(false);
  });

  it('returns the same reference when modal flags already match', () => {
    const s0 = base();
    expect(studioReducer(s0, { type: 'closeGallery' })).toBe(s0);
    expect(studioReducer(s0, { type: 'closeSandbox' })).toBe(s0);
    const open = studioReducer(studioReducer(s0, { type: 'openGallery' }), { type: 'openSandbox' });
    expect(studioReducer(open, { type: 'openGallery' })).toBe(open);
    expect(studioReducer(open, { type: 'openSandbox' })).toBe(open);
  });

  it('does not mutate the previous state', () => {
    const s0 = base();
    const snapshot = { ...s0 };
    studioReducer(s0, { type: 'toggleSidebar', side: 'left' });
    studioReducer(s0, { type: 'openGallery' });
    studioReducer(s0, { type: 'set', key: 'loading', value: false });
    expect(s0).toEqual(snapshot);
  });

  it('returns state unchanged for unknown actions', () => {
    const s0 = base();
    expect(studioReducer(s0, { type: '__unknown__' } as never)).toBe(s0);
  });
});
