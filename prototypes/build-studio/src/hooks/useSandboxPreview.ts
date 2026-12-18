import { useMemo, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import { parts as seedParts } from '../../backend/data/sffwiki_seed.json';
import type { StudioEngine } from '../engine/StudioEngine';
import type { GlbValidationReport } from '../engine/domain/glbValidator';
import type { HardwareCatalogItem, PartCategory, StudioConfig } from '../engine/domain/types';
import { useI18n } from '../i18n';

export type Vec3 = [number, number, number];

export interface SandboxPreviewOptions {
  engineRef: MutableRefObject<StudioEngine | null>;
  catalogParts: HardwareCatalogItem[];
  activeCaseName: string;
  patchConfig: (patch: Partial<StudioConfig>) => void;
  showToast: (msg: string) => void;
}

export interface SandboxPreview {
  sandboxReport: GlbValidationReport | null;
  sandboxReportRef: MutableRefObject<GlbValidationReport | null>;
  /** Set true on unmount so late validator reports are disposed instead of stored. */
  unmountedRef: MutableRefObject<boolean>;
  sandboxPreviewActive: boolean;
  setSandboxPreviewActive: Dispatch<SetStateAction<boolean>>;
  sandboxRotDeg: Vec3;
  sandboxOffsetMm: Vec3;
  sandboxParts: HardwareCatalogItem[];
  handleSandboxReportChange: (next: GlbValidationReport | null) => void;
  handleMountSandboxPreview: (partCategory: PartCategory) => void;
  handleClearSandboxPreview: () => void;
  nudgeSandboxRot: (axis: 0 | 1 | 2) => void;
  nudgeSandboxOffset: (axis: 0 | 1 | 2, deltaMm: number) => void;
  resetSandboxTransform: () => void;
}

export function useSandboxPreview({
  engineRef,
  catalogParts,
  activeCaseName,
  patchConfig,
  showToast,
}: SandboxPreviewOptions): SandboxPreview {
  const { t } = useI18n();
  const sandboxParts = useMemo(() => catalogParts.map(part => {
    if (part.wikiTitle) return part;
    const seed = seedParts.find(item => item.id === part.id);
    return seed ? { ...part, wikiTitle: seed.wikiTitle } : part;
  }), [catalogParts]);
  const [sandboxReport, setSandboxReport] = useState<GlbValidationReport | null>(null);
  const [sandboxPreviewActive, setSandboxPreviewActive] = useState(false);
  const [sandboxRotDeg, setSandboxRotDeg] = useState<Vec3>([0, 0, 0]);
  const [sandboxOffsetMm, setSandboxOffsetMm] = useState<Vec3>([0, 0, 0]);
  const sandboxReportRef = useRef<GlbValidationReport | null>(null);
  const unmountedRef = useRef(false);

  const handleSandboxReportChange = (next: GlbValidationReport | null) => {
    if (unmountedRef.current) {
      next?.dispose();
      return;
    }
    const engine = engineRef.current;
    engine?.clearSandboxPreview(false);
    setSandboxPreviewActive(false);
    sandboxReportRef.current?.dispose(engine?.getSandboxProtectedTextures());
    sandboxReportRef.current = next;
    setSandboxReport(next);
    setSandboxRotDeg([0, 0, 0]);
    setSandboxOffsetMm([0, 0, 0]);
  };

  const handleMountSandboxPreview = (partCategory: PartCategory) => {
    const engine = engineRef.current;
    const report = sandboxReportRef.current;
    if (!engine || !report) return;
    // Datum v2: a conforming GLB's origin is its mate_primary, so the neutral mount needs no rotation.
    const nextRot: Vec3 = sandboxRotDeg;
    const ok = engine.mountSandboxPreviewPart(partCategory, report.sceneRoot, {
      rotDeg: nextRot,
      offsetMm: sandboxOffsetMm,
    });
    if (!ok) {
      showToast(t('toast.sandboxNoSocket', { caseName: activeCaseName }));
      return;
    }
    setSandboxPreviewActive(true);
    patchConfig({ sidePanelOpen: true });
    engine.setCameraAngle('interior', true);
    showToast(t('toast.sandboxMounted', { fileName: report.metrics.fileName }));
  };

  const handleClearSandboxPreview = () => {
    engineRef.current?.clearSandboxPreview();
    setSandboxPreviewActive(false);
    showToast(t('toast.sandboxCleared'));
  };

  const nudgeSandboxRot = (axis: 0 | 1 | 2) => {
    const next: Vec3 = [...sandboxRotDeg];
    next[axis] = (next[axis] + 90) % 360;
    setSandboxRotDeg(next);
    engineRef.current?.updateSandboxPreviewTransform(next, sandboxOffsetMm);
  };

  const nudgeSandboxOffset = (axis: 0 | 1 | 2, deltaMm: number) => {
    const next: Vec3 = [...sandboxOffsetMm];
    next[axis] = Math.max(-150, Math.min(150, next[axis] + deltaMm));
    setSandboxOffsetMm(next);
    engineRef.current?.updateSandboxPreviewTransform(sandboxRotDeg, next);
  };

  const resetSandboxTransform = () => {
    const z: Vec3 = [0, 0, 0];
    setSandboxRotDeg(z);
    setSandboxOffsetMm(z);
    engineRef.current?.updateSandboxPreviewTransform(z, z);
  };

  return {
    sandboxReport,
    sandboxReportRef,
    unmountedRef,
    sandboxPreviewActive,
    setSandboxPreviewActive,
    sandboxRotDeg,
    sandboxOffsetMm,
    sandboxParts,
    handleSandboxReportChange,
    handleMountSandboxPreview,
    handleClearSandboxPreview,
    nudgeSandboxRot,
    nudgeSandboxOffset,
    resetSandboxTransform,
  };
}
