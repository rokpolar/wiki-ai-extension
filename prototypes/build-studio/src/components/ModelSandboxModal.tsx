import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Box,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Eye,
  Info,
  Upload,
  X,
  XCircle,
} from 'lucide-react';
import type { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import {
  MAX_SANDBOX_GLB_BYTES,
  SANDBOX_CATEGORY_BUDGETS,
  type GlbValidationReport,
  type SandboxAssetCategory,
  type TargetDimensionsMm,
  extractTargetDimsFromPart,
  formatReportMarkdown,
  getAiPromptTemplate,
  validateGlbBuffer,
} from '../engine/glbValidator';
import type { HardwareCatalogItem, PartCategory } from '../engine/types';

interface ModelSandboxModalProps {
  open: boolean;
  caseName: string;
  catalogParts: HardwareCatalogItem[];
  report: GlbValidationReport | null;
  previewActive: boolean;
  getKtx2Loader: () => KTX2Loader | null;
  onReportChange: (next: GlbValidationReport | null) => void;
  onMountPreview: (category: PartCategory) => void;
  onClearPreview: () => void;
  onCopyToast: (msg: string) => void;
  onClose: () => void;
}

const CATEGORIES: SandboxAssetCategory[] = [
  'gpu',
  'cooler',
  'aio',
  'psu',
  'mobo',
  'ram',
  'fan_top',
  'fan_rear',
  'case',
];

function fmtBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

export function ModelSandboxModal({
  open,
  caseName,
  catalogParts,
  report,
  previewActive,
  getKtx2Loader,
  onReportChange,
  onMountPreview,
  onClearPreview,
  onCopyToast,
  onClose,
}: ModelSandboxModalProps) {
  const [category, setCategory] = useState<SandboxAssetCategory>('cooler');
  const [targetPartId, setTargetPartId] = useState<string>('');
  const [manualW, setManualW] = useState('');
  const [manualH, setManualH] = useState('');
  const [manualD, setManualD] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [validating, setValidating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showPrompt, setShowPrompt] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const lastFileRef = useRef<{ buffer: ArrayBuffer; name: string } | null>(null);
  const lastValidatedKeyRef = useRef<string>('');
  const valSeqRef = useRef(0);

  const budget = SANDBOX_CATEGORY_BUDGETS[category];

  const matchingDbParts = useMemo(() => {
    const partCat = budget.targetPartCategory;
    if (!partCat) return [];
    return catalogParts.filter((p) => p.category === partCat);
  }, [catalogParts, budget.targetPartCategory]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const computeTargetDims = (
    wStr = manualW,
    hStr = manualH,
    dStr = manualD
  ): TargetDimensionsMm => {
    const parsePos = (s: string): number | undefined => {
      const n = Number(s);
      return Number.isFinite(n) && n > 0 ? n : undefined;
    };
    return {
      widthMm: parsePos(wStr),
      heightMm: parsePos(hStr),
      depthMm: parsePos(dStr),
    };
  };

  const runValidation = async (
    buffer: ArrayBuffer,
    fileName: string,
    cat: SandboxAssetCategory,
    dims: TargetDimensionsMm
  ) => {
    const seq = ++valSeqRef.current;
    lastValidatedKeyRef.current = `${fileName}|${cat}|${dims.widthMm ?? ''}|${dims.heightMm ?? ''}|${dims.depthMm ?? ''}`;
    setValidating(true);
    setError(null);
    try {
      const nextReport = await validateGlbBuffer(buffer, fileName, cat, dims, getKtx2Loader());
      if (seq !== valSeqRef.current) {
        nextReport.dispose();
        return;
      }
      onReportChange(nextReport);
    } catch (err) {
      if (seq !== valSeqRef.current) return;
      onReportChange(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (seq === valSeqRef.current) {
        setValidating(false);
      }
    }
  };

  const handleFile = async (file: File) => {
    try {
      if (!file.name.toLowerCase().endsWith('.glb')) {
        setError('.glb (glTF 2.0 Binary) 파일만 검수할 수 있습니다.');
        return;
      }
      if (file.size > MAX_SANDBOX_GLB_BYTES) {
        setError(`파일 용량이 50MB 상한을 초과합니다 (${fmtBytes(file.size)}).`);
        return;
      }
      const buffer = await file.arrayBuffer();
      lastFileRef.current = { buffer, name: file.name };
      await runValidation(buffer, file.name, category, computeTargetDims());
    } catch (err) {
      setError(err instanceof Error ? err.message : '파일을 읽는 중 오류가 발생했습니다.');
    }
  };

  const handleCategoryChange = (nextCat: SandboxAssetCategory) => {
    setCategory(nextCat);
    setTargetPartId('');
    setManualW('');
    setManualH('');
    setManualD('');
    if (lastFileRef.current) {
      void runValidation(lastFileRef.current.buffer, lastFileRef.current.name, nextCat, {});
    }
  };

  const handleDbPartChange = (pid: string) => {
    setTargetPartId(pid);
    const part = matchingDbParts.find((p) => p.id === pid) ?? null;
    const extracted = extractTargetDimsFromPart(part);
    const w = extracted.widthMm != null ? String(extracted.widthMm) : '';
    const h = extracted.heightMm != null ? String(extracted.heightMm) : '';
    const d = extracted.depthMm != null ? String(extracted.depthMm) : '';
    setManualW(w);
    setManualH(h);
    setManualD(d);
    if (lastFileRef.current) {
      void runValidation(
        lastFileRef.current.buffer,
        lastFileRef.current.name,
        category,
        computeTargetDims(w, h, d)
      );
    }
  };

  const handleRevalidateDims = () => {
    if (!lastFileRef.current) return;
    const dims = computeTargetDims();
    const nextKey = `${lastFileRef.current.name}|${category}|${dims.widthMm ?? ''}|${dims.heightMm ?? ''}|${dims.depthMm ?? ''}`;
    if (nextKey === lastValidatedKeyRef.current) return;
    void runValidation(
      lastFileRef.current.buffer,
      lastFileRef.current.name,
      category,
      dims
    );
  };

  const handleCopyReport = async () => {
    if (!report) return;
    const md = formatReportMarkdown(report);
    try {
      await navigator.clipboard.writeText(md);
      onCopyToast('검수 리포트(Markdown)를 클립보드에 복사했습니다.');
    } catch {
      onCopyToast('클립보드 복사에 실패했습니다.');
    }
  };

  const handleCopyPrompt = async () => {
    const tpl = getAiPromptTemplate(category);
    try {
      await navigator.clipboard.writeText(tpl);
      onCopyToast(`${budget.label} AI 프롬프트 템플릿을 복사했습니다.`);
    } catch {
      onCopyToast('클립보드 복사에 실패했습니다.');
    }
  };

  if (!open) return null;

  const mountableCategory = budget.targetPartCategory;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="커뮤니티 3D 모델 자동 검수 샌드박스"
      onClick={onClose}
    >
      <div className="modal-card sandbox-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <Box size={16} />
            <h2>커뮤니티 3D 모델 자동 검수 샌드박스</h2>
            <span className="gallery-count">100% 브라우저 로컬 검수</span>
          </div>
          <button type="button" className="icon-close-btn" onClick={onClose} aria-label="닫기">
            <X size={16} />
          </button>
        </div>

        <div className="sandbox-body">
          {/* LEFT COLUMN: Upload & Spec Target */}
          <div className="sandbox-col left">
            <label className="field-group">
              <span>에셋 카테고리 (규격 예산 기준)</span>
              <select
                value={category}
                onChange={(e) => handleCategoryChange(e.target.value as SandboxAssetCategory)}
              >
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {SANDBOX_CATEGORY_BUDGETS[c].label}
                  </option>
                ))}
              </select>
            </label>

            {matchingDbParts.length > 0 && (
              <label className="field-group">
                <span>SFFWiki DB 치수 대조 부품 (선택 · ±5mm 검증)</span>
                <select value={targetPartId} onChange={(e) => handleDbPartChange(e.target.value)}>
                  <option value="">직접 입력 또는 대조 안 함</option>
                  {matchingDbParts.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name.replace(/^★\s*|\s*★$/g, '')}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <div className="field-group">
              <span>목표 치수 직접 입력 (mm · 선택)</span>
              <div className="sandbox-dim-row">
                <input
                  type="number"
                  className="text-input"
                  placeholder="W"
                  min={1}
                  max={1000}
                  value={manualW}
                  onChange={(e) => setManualW(e.target.value)}
                  onBlur={handleRevalidateDims}
                />
                <input
                  type="number"
                  className="text-input"
                  placeholder="H"
                  min={1}
                  max={1000}
                  value={manualH}
                  onChange={(e) => setManualH(e.target.value)}
                  onBlur={handleRevalidateDims}
                />
                <input
                  type="number"
                  className="text-input"
                  placeholder="D"
                  min={1}
                  max={1000}
                  value={manualD}
                  onChange={(e) => setManualD(e.target.value)}
                  onBlur={handleRevalidateDims}
                />
              </div>
            </div>

            <div
              className={`sandbox-dropzone ${dragOver ? 'drag-over' : ''}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                const f = e.dataTransfer.files?.[0];
                if (f) void handleFile(f);
              }}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload size={22} />
              <strong>.glb 파일을 드래그하거나 클릭해 선택</strong>
              <span>
                권장 ≤{budget.recTris.toLocaleString()} tris · 목표 ≤{fmtBytes(budget.targetBytes)} ·
                서버 업로드 없음
              </span>
              <input
                ref={fileInputRef}
                type="file"
                accept=".glb"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleFile(f);
                  e.target.value = '';
                }}
              />
            </div>

            {error && (
              <div className="notice-item warn">
                <AlertTriangle size={14} />
                <span>{error}</span>
              </div>
            )}

            <div className="sandbox-prompt-box">
              <button
                type="button"
                className="sandbox-prompt-toggle"
                onClick={() => setShowPrompt((v) => !v)}
              >
                <span>Blender AI 프롬프트 템플릿 ({budget.label})</span>
                {showPrompt ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              </button>
              {showPrompt && (
                <div className="sandbox-prompt-content">
                  <pre>{getAiPromptTemplate(category)}</pre>
                  <button type="button" className="top-btn" onClick={() => void handleCopyPrompt()}>
                    <Copy size={13} /> 프롬프트 복사
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* RIGHT COLUMN: Automated Checklist & Live Mount Preview */}
          <div className="sandbox-col right">
            {validating ? (
              <div className="gallery-empty">GLB 지오메트리·재질·소켓 분석 중...</div>
            ) : !report ? (
              <div className="gallery-empty">
                <Box size={26} />
                <p>
                  `.glb` 파일을 올려 주시면 바운딩 박스(mm), 음수 스케일, 필수 `socket_*`/`mate_*`
                  노드, 폴리곤·용량 예산, 표준 `SFF_*` PBR 재질을 즉시 검증합니다.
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
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
