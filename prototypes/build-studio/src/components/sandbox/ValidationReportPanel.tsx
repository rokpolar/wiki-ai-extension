import { AlertTriangle, Box, CheckCircle2, Copy, Eye, Info, LoaderCircle, XCircle } from 'lucide-react';
import { SANDBOX_CATEGORY_BUDGETS, type GlbValidationReport, type SandboxAssetCategory } from '../../engine/domain/glbValidator';
import type { PartCategory } from '../../engine/domain/types';
import { translateSandboxCategory, useI18n } from '../../i18n';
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
  const { locale, t } = useI18n();
  const mountableCategory = budget.targetPartCategory;
  return validating ? (
        <div className="sandbox-empty" role="status"><LoaderCircle size={22} className="sandbox-spin" />{t('sandbox.report.validating')}</div>
      ) : !report ? (
        <div className="sandbox-empty">
          <Box size={26} />
          <p>
            <code>.glb</code>{t('sandbox.report.emptyPre')}<code>socket_*</code>/<code>mate_*</code>{t('sandbox.report.emptyPost')}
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
                {translateSandboxCategory(report.category, locale)} / {fmtBytes(report.metrics.fileBytes)}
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
              <span>{t('sandbox.report.metricDims')}</span>
              <strong>{report.metrics.dimensionsMm.join(' × ')} mm</strong>
            </div>
            <div className="sandbox-metric-card">
              <span>{t('sandbox.report.metricTris')}</span>
              <strong>
                {t('sandbox.report.trisValue', {
                  tris: report.metrics.triangles.toLocaleString(),
                  meshes: report.metrics.meshes,
                })}
              </strong>
            </div>
            <div className="sandbox-metric-card">
              <span>{t('sandbox.report.metricMats')}</span>
              <strong>
                {t('sandbox.report.matsValue', {
                  mats: report.metrics.materialCount,
                  tex: report.metrics.textureCount,
                })}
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
              <span>{t('sandbox.report.detectedNodes')}</span>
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
                    ? t('sandbox.report.negScaleTitle')
                    : t('sandbox.report.mountPreviewTitle', { caseName })
                }
                onClick={() => {
                  onMountPreview(mountableCategory);
                  onClose();
                }}
              >
                <Eye size={14} /> {t('sandbox.report.mountPreviewBtn', { caseName })}
              </button>
            )}
            {previewActive && (
              <button type="button" className="top-btn" onClick={onClearPreview}>
                {t('sandbox.report.clearPreview')}
              </button>
            )}
            <button
              type="button"
              className="top-btn"
              onClick={() => void handleCopyReport()}
            >
              <Copy size={14} /> {t('sandbox.report.copyMd')}
            </button>
          </div>
        </>
      );
}
