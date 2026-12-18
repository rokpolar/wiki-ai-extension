import { AlertTriangle, Box, CheckCircle2, Copy, Eye, Info, XCircle } from 'lucide-react';
import { SANDBOX_CATEGORY_BUDGETS, type GlbValidationReport, type SandboxAssetCategory } from '../../engine/domain/glbValidator';
import type { PartCategory } from '../../engine/domain/types';
import { fmtBytes } from './sandboxUtils';

/** Right-column GLB validation result: verdict, metrics, check list and preview actions. */
export function ValidationReportPanel({
  validating, report, budget, caseName, previewActive, onMountPreview, onClearPreview, onClose, handleCopyReport,
}: {
  validating: boolean;
  report: GlbValidationReport | null;
  budget: (typeof SANDBOX_CATEGORY_BUDGETS)[SandboxAssetCategory];
  caseName: string;
  previewActive: boolean;
  onMountPreview: (category: PartCategory) => void;
  onClearPreview: () => void;
  onClose: () => void;
  handleCopyReport: () => Promise<void>;
}) {
  const mountableCategory = budget.targetPartCategory;
  return validating ? (
        <div className="gallery-empty">GLB 지오메트리·재질·소켓 분석 중...</div>
      ) : !report ? (
        <div className="gallery-empty">
          <Box size={26} />
          <p>
            <code>.glb</code> 파일을 올려 주시면 바운딩 박스(mm), 음수 스케일, 필수 <code>socket_*</code>/<code>mate_*</code>
            {' '}노드, 폴리곤·용량 예산, 표준 <code>SFF_*</code> PBR 재질을 즉시 검증합니다.
          </p>
        </div>
      ) : (
        <>
          <div className="sandbox-verdict-row">
            <div>
              <div className="sandbox-filename" title={report.metrics.fileName}>
                {report.metrics.fileName}
              </div>
              <div className="sandbox-submeta">
                {budget.label} · {fmtBytes(report.metrics.fileBytes)}
              </div>
            </div>
            <span className={`verdict-pill ${report.verdict}`}>
              {report.verdict === 'pass'
                ? 'PASS'
                : report.verdict === 'warn'
                  ? 'WARN'
                  : 'FAIL'}
            </span>
          </div>

          <div className="sandbox-metrics-grid">
            <div className="sandbox-metric-card">
              <span>실측 치수 (W×H×D)</span>
              <strong>{report.metrics.dimensionsMm.join(' × ')} mm</strong>
            </div>
            <div className="sandbox-metric-card">
              <span>삼각형 / 메시</span>
              <strong>
                {report.metrics.triangles.toLocaleString()} tris · {report.metrics.meshes}개
              </strong>
            </div>
            <div className="sandbox-metric-card">
              <span>재질 / 텍스처</span>
              <strong>
                {report.metrics.materialCount}재질 · {report.metrics.textureCount}텍스처
                {report.metrics.maxTexturePx > 0 ? ` (${report.metrics.maxTexturePx}px)` : ''}
              </strong>
            </div>
          </div>

          <div className="sandbox-check-list">
            {report.checks.map((c) => (
              <div key={c.id} className={`sandbox-check-item ${c.severity}`}>
                {c.severity === 'pass' ? (
                  <CheckCircle2 size={14} />
                ) : c.severity === 'warn' ? (
                  <AlertTriangle size={14} />
                ) : c.severity === 'fail' ? (
                  <XCircle size={14} />
                ) : (
                  <Info size={14} />
                )}
                <div>
                  <strong>{c.label}</strong>
                  <span>{c.detail}</span>
                </div>
              </div>
            ))}
          </div>

          {report.metrics.detectedNodes.length > 0 && (
            <div className="sandbox-tag-block">
              <span>감지된 표준 소켓·포트</span>
              <div className="gallery-parts-chips">
                {report.metrics.detectedNodes.map((n) => (
                  <span key={n}>{n}</span>
                ))}
              </div>
            </div>
          )}

          <div className="sandbox-actions">
            {mountableCategory && (
              <button
                type="button"
                className="top-btn primary"
                disabled={report.metrics.hasNegativeScale}
                title={
                  report.metrics.hasNegativeScale
                    ? '음수 스케일 오류를 먼저 수정해 주세요'
                    : `${caseName}의 해당 소켓에 임시 장착해 위치·방향을 직접 확인합니다`
                }
                onClick={() => {
                  onMountPreview(mountableCategory);
                  onClose();
                }}
              >
                <Eye size={14} /> {caseName}에 임시 장착 프리뷰
              </button>
            )}
            {previewActive && (
              <button type="button" className="top-btn" onClick={onClearPreview}>
                프리뷰 해제
              </button>
            )}
            <button
              type="button"
              className="top-btn"
              onClick={() => void handleCopyReport()}
            >
              <Copy size={14} /> 리포트 복사 (MD)
            </button>
          </div>
        </>
      );
}
