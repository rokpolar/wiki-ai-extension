import { Box } from 'lucide-react';
import type { GlbValidationReport } from '../../engine/domain/glbValidator';
import { useI18n } from '../../i18n';

type Axis = 0 | 1 | 2;

export interface SandboxPreviewHudProps {
  report: GlbValidationReport;
  rotDeg: [number, number, number];
  comparing: boolean;
  onNudgeRot: (axis: Axis) => void;
  onNudgeOffset: (axis: Axis, deltaMm: number) => void;
  onReset: () => void;
  onOpenReport: () => void;
  onClear: () => void;
}

export function SandboxPreviewHud({
  report,
  rotDeg,
  comparing,
  onNudgeRot,
  onNudgeOffset,
  onReset,
  onOpenReport,
  onClear,
}: SandboxPreviewHudProps) {
  const { t } = useI18n();
  return (
    <div className="sandbox-preview-hud">
      <div className="sandbox-hud-title">
        <Box size={13} />
        <strong title={report.metrics.fileName}>
          {t('sandboxHud.mounted', { fileName: report.metrics.fileName })}
        </strong>
      </div>
      <div className="sandbox-hud-controls">
        <button type="button" className="top-btn sm" title={t('sandboxHud.rotXTitle')} onClick={() => onNudgeRot(0)}>
          {t('sandboxHud.rotX', { deg: rotDeg[0] })}
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.rotYTitle')} onClick={() => onNudgeRot(1)}>
          {t('sandboxHud.rotY', { deg: rotDeg[1] })}
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.rotZTitle')} onClick={() => onNudgeRot(2)}>
          {t('sandboxHud.rotZ', { deg: rotDeg[2] })}
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.moveAxisTitle', { axis: 'X', delta: '-5' })} onClick={() => onNudgeOffset(0, -5)}>
          X-5mm
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.moveAxisTitle', { axis: 'X', delta: '+5' })} onClick={() => onNudgeOffset(0, 5)}>
          X+5mm
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.moveAxisTitle', { axis: 'Y', delta: '-5' })} onClick={() => onNudgeOffset(1, -5)}>
          Y-5mm
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.moveAxisTitle', { axis: 'Y', delta: '+5' })} onClick={() => onNudgeOffset(1, 5)}>
          Y+5mm
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.moveAxisTitle', { axis: 'Z', delta: '-5' })} onClick={() => onNudgeOffset(2, -5)}>
          Z-5mm
        </button>
        <button type="button" className="top-btn sm" title={t('sandboxHud.moveAxisTitle', { axis: 'Z', delta: '+5' })} onClick={() => onNudgeOffset(2, 5)}>
          Z+5mm
        </button>
        <button type="button" className="top-btn sm" onClick={onReset}>
          {t('common.reset')}
        </button>
        <button type="button" className="top-btn sm" disabled={comparing} onClick={onOpenReport}>
          {t('sandboxHud.report')}
        </button>
        <button
          type="button"
          className="top-btn sm danger"
          onClick={onClear}
        >
          {t('common.clear')}
        </button>
      </div>
    </div>
  );
}
