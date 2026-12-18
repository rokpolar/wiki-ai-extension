import { Box } from 'lucide-react';
import type { GlbValidationReport } from '../../engine/domain/glbValidator';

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
  return (
    <div className="sandbox-preview-hud">
      <div className="sandbox-hud-title">
        <Box size={13} />
        <strong title={report.metrics.fileName}>
          임시 장착: {report.metrics.fileName}
        </strong>
      </div>
      <div className="sandbox-hud-controls">
        <button type="button" title="X축 +90° 회전" onClick={() => onNudgeRot(0)}>
          회전X {rotDeg[0]}°
        </button>
        <button type="button" title="Y축 +90° 회전" onClick={() => onNudgeRot(1)}>
          회전Y {rotDeg[1]}°
        </button>
        <button type="button" title="Z축 +90° 회전" onClick={() => onNudgeRot(2)}>
          회전Z {rotDeg[2]}°
        </button>
        <button type="button" title="X축 -5mm 이동" onClick={() => onNudgeOffset(0, -5)}>
          X-5mm
        </button>
        <button type="button" title="X축 +5mm 이동" onClick={() => onNudgeOffset(0, 5)}>
          X+5mm
        </button>
        <button type="button" title="Y축 -5mm 이동" onClick={() => onNudgeOffset(1, -5)}>
          Y-5mm
        </button>
        <button type="button" title="Y축 +5mm 이동" onClick={() => onNudgeOffset(1, 5)}>
          Y+5mm
        </button>
        <button type="button" title="Z축 -5mm 이동" onClick={() => onNudgeOffset(2, -5)}>
          Z-5mm
        </button>
        <button type="button" title="Z축 +5mm 이동" onClick={() => onNudgeOffset(2, 5)}>
          Z+5mm
        </button>
        <button type="button" onClick={onReset}>
          초기화
        </button>
        <button type="button" disabled={comparing} onClick={onOpenReport}>
          리포트
        </button>
        <button
          type="button"
          className="danger"
          onClick={onClear}
        >
          해제
        </button>
      </div>
    </div>
  );
}
