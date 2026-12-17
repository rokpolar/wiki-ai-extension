import {
  listModelSubmissions, reviewModelSubmission, searchWikiPages, submitCommunityModel,
  verifyWikiPage, StudioApiError, type ModelSubmission, type SubmissionStatus,
  type WikiPageVerification, type WikiSearchItem,
} from '../api/studioApi';
import { isSafeHttpUrl } from '../utils/studioConfig';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { Object3D } from 'three';
import {
  AlertTriangle,
  Box,
  CheckCircle2,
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
  ASSET_COMPAT_RULES,
  formatReportMarkdown,
  getAiPromptTemplate,
  validateGlbBuffer,
} from '../engine/glbValidator';
import { mountDatumPreview, type PsuGuideForm } from '../engine/datumGuides';
import { buildModelingPrompt } from '../engine/modelingPrompts';
import type { HardwareCatalogItem, PartCategory } from '../engine/types';

interface ModelSandboxModalProps {
  open: boolean;
  apiConnected: boolean;
  cases: Array<{ id: string; name: string; wikiTitle?: string; wikiUrl?: string; glbUrl?: string; dimensionsMm?: number[] }>;
  sandboxRotDeg: [number, number, number];
  sandboxOffsetMm: [number, number, number];
  onRefreshCatalog: () => void | Promise<void>;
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
  open, apiConnected, cases, sandboxRotDeg, sandboxOffsetMm, onRefreshCatalog,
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
  const [tab, setTab] = useState('검수 · 직접 업로드');
  const [title, setTitle] = useState('');
  const [suggestions, setSuggestions] = useState<WikiSearchItem[]>([]);
  const [page, setPage] = useState<WikiPageVerification | null>(null);
  const [wikiError, setWikiError] = useState('');
  const verification = useRef<AbortController | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [author, setAuthor] = useState('');
  const [license, setLicense] = useState('CC-BY-4.0');
  const [note, setNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState<ModelSubmission | null>(null);
  const [submitError, setSubmitError] = useState('');
  const [showAll, setShowAll] = useState(false);
  const [manualW, setManualW] = useState('');
  const [manualH, setManualH] = useState('');
  const [manualD, setManualD] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [validating, setValidating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [promptName, setPromptName] = useState('');
  const [promptW, setPromptW] = useState('');
  const [promptD, setPromptD] = useState('');
  const [promptH, setPromptH] = useState('');
  const [promptNotes, setPromptNotes] = useState('');
  const [promptIface, setPromptIface] = useState('psu.sfx.v1');
  const [promptCopied, setPromptCopied] = useState(false);
  const promptCopiedTimer = useRef<number | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const lastFileRef = useRef<File | null>(null);
  const budget = SANDBOX_CATEGORY_BUDGETS[category];
  const modelingPrompt = useMemo(() => buildModelingPrompt({
    category,
    productName: promptName,
    dimensionsMm: { width: Number(promptW), depth: Number(promptD), height: Number(promptH) },
    mountInterface: category === 'psu' ? promptIface : undefined,
    notes: promptNotes,
  }), [category, promptName, promptW, promptD, promptH, promptNotes, promptIface]);
  const localItems = useMemo(() => {
    const items: WikiSearchItem[] = [];
    const source = category === 'case' ? cases : catalogParts.filter(p => p.category === budget.targetPartCategory);
    for (const item of source) {
      if (!item.wikiTitle) continue;
      items.push({
        wikiTitle: item.wikiTitle, wikiUrl: item.wikiUrl || wikiLink(item.wikiTitle),
        kind: category === 'case' ? 'case' : 'part', source: 'local', matchedId: item.id,
        hasExistingModel: !!item.glbUrl, brand: 'brand' in item ? item.brand : '',
        specs: 'specs' in item ? item.specs : { dimensionsMm: item.dimensionsMm },
      });
    }
    return items;
  }, [cases, catalogParts, category, budget]);

  useEffect(() => {
    setSuggestions([]);
    if (!open || tab !== '검수 · 직접 업로드' || !title.trim() || page || verifying) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const items = apiConnected
          ? (await searchWikiPages(title.trim(), category, 12, controller.signal)).items
          : localItems.filter(i => i.wikiTitle.toLowerCase().includes(title.trim().toLowerCase()));
        if (!controller.signal.aborted) setSuggestions(items);
      } catch {
        if (!controller.signal.aborted) setWikiError('문서 검색 실패 · 제목으로 직접 확인해 주세요.');
      }
    }, 220);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [open, title, category, page, verifying, apiConnected, localItems, tab]);

  function resetPage(value: string) {
    verification.current?.abort();
    setVerifying(false);
    setTitle(value);
    setPage(null);
    setWikiError('');
    setSubmitError('');
    setSubmitted(null);
    setManualW('');
    setManualH('');
    setManualD('');
  }

  async function verify(value: string) {
    const query = value.trim();
    resetPage(query);
    const controller = new AbortController();
    verification.current = controller;
    setVerifying(true);
    try {
      const match = localItems.find(item => item.wikiTitle.toLowerCase() === query.toLowerCase());
      const result: WikiPageVerification = apiConnected
        ? await verifyWikiPage(query, category, controller.signal)
        : match ? { ...match, exists: true } : {
          exists: false, wikiTitle: query, source: 'local', hasExistingModel: false, specs: {},
          createUrl: wikiLink(query) + '?action=edit',
        };
      if (controller.signal.aborted) return;
      setPage(result);
      setTitle(result.wikiTitle);
      if (result.exists) {
        const specs = result.specs ?? {};
        const [w, h, d] = Array.isArray(specs.dimensionsMm) ? specs.dimensionsMm :
          specs.fanSizeMm ? [specs.fanSizeMm, specs.fanThicknessMm ?? specs.heightMm, specs.fanSizeMm]
            : [specs.widthMm, specs.heightMm, specs.lengthMm];
        setManualW(String(w ?? ''));
        setManualH(String(h ?? ''));
        setManualD(String(d ?? ''));
      }
    } catch (err) {
      if (!controller.signal.aborted) setWikiError(String(err));
    } finally {
      if (!controller.signal.aborted) setVerifying(false);
    }
  }

  useEffect(() => () => verification.current?.abort(), []);
  useEffect(() => () => {
    if (promptCopiedTimer.current) window.clearTimeout(promptCopiedTimer.current);
  }, []);
  useEffect(() => { resetPage(''); }, [apiConnected]);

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

  function handleFile(file: File) {
    setSubmitted(null);
    setSubmitError('');
    setError(null);
    lastFileRef.current = null;
    onReportChange(null);
    if (!file.name.toLowerCase().endsWith('.glb') || file.size > MAX_SANDBOX_GLB_BYTES) {
      setSelectedFile(null);
      setValidating(false);
      setError('50MB 이하 .glb 파일만 검수할 수 있습니다.');
      return;
    }
    setSelectedFile(file);
  }

  useEffect(() => {
    if (!selectedFile) return;
    let cancelled = false;
    lastFileRef.current = null;
    setValidating(true);
    setError(null);
    setSubmitError('');
    const validate = async () => {
      try {
        const buffer = await selectedFile.arrayBuffer();
        if (cancelled) return;
        const next = await validateGlbBuffer(buffer, selectedFile.name, category, computeTargetDims(), getKtx2Loader());
        if (cancelled) return next.dispose();
        lastFileRef.current = selectedFile;
        onReportChange(next);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
          onReportChange(null);
        }
      } finally {
        if (!cancelled) setValidating(false);
      }
    };
    void validate();
    return () => { cancelled = true; };
  }, [selectedFile, category, manualW, manualH, manualD]);

  const hint = !apiConnected ? 'API 연결 필요' : !page?.exists ? 'SFFWiki 문서 존재 확인 필요'
    : validating ? '검수 중' : !lastFileRef.current || !report ? 'GLB 파일 선택 필요'
    : !report.eligibleForSubmission || report.category !== category ? '검수 FAIL 항목 수정 필요'
    : submitting ? '제출 중' : '';

  async function submit() {
    const file = lastFileRef.current;
    if (hint || !file || !page) return;
    setSubmitting(true);
    setSubmitError('');
    setSubmitted(null);
    try {
      setSubmitted(await submitCommunityModel({
        file, category, wikiTitle: page.wikiTitle, author, license, note,
        suggestedRotDeg: previewActive ? sandboxRotDeg : [0, 0, 0],
        suggestedOffsetMm: sandboxOffsetMm,
      }));
    } catch (err) {
      if (err instanceof StudioApiError) {
        if (err.code === 'wiki_page_required') setPage({ ...page, exists: false, createUrl: err.createUrl });
        const details = err.validation?.checks?.filter(c => c.severity === 'fail').map(c => c.detail) ?? [];
        setSubmitError([err.message, ...details].join(' · '));
      } else setSubmitError(String(err));
    } finally {
      setSubmitting(false);
    }
  }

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
  const selector = <label className="field-group">
    <span>에셋 카테고리</span>
    <select aria-label="카테고리 선택" value={category} disabled={submitting} onChange={e => {
      setCategory(e.target.value as SandboxAssetCategory);
      resetPage('');
    }}>
      {CATEGORIES.map(c => <option key={c} value={c}>{SANDBOX_CATEGORY_BUDGETS[c].label}</option>)}
    </select>
  </label>;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="3D 모델 올리기"
      onClick={onClose}
    >
      <div className="modal-card sandbox-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <Box size={16} />
            <h2>3D 모델 올리기</h2>
            <span className="gallery-count">{apiConnected ? 'SFFWiki 연결됨' : '오프라인 · 로컬 검수'}</span>
          </div>
          <button type="button" className="icon-close-btn" onClick={onClose} aria-label="닫기">
            <X size={16} />
          </button>
        </div>

        <nav className="sandbox-tabs">
          {['검수 · 직접 업로드', '표준 모델링 프롬프트', '부품 호환성 규칙', '제출 현황'].map(name =>
            <button className="top-btn" aria-pressed={tab === name} key={name}
              onClick={() => setTab(name)}>{name}</button>)}
        </nav>
        {tab === '표준 모델링 프롬프트' ? (
          <ModelingPromptPanel
            selector={selector}
            category={category}
            prompt={modelingPrompt}
            name={promptName}
            onName={setPromptName}
            width={promptW}
            depth={promptD}
            height={promptH}
            onWidth={setPromptW}
            onDepth={setPromptD}
            onHeight={setPromptH}
            notes={promptNotes}
            onNotes={setPromptNotes}
            iface={promptIface}
            onIface={setPromptIface}
            copied={promptCopied}
            onCopy={async () => {
              try {
                await navigator.clipboard.writeText(modelingPrompt);
                setPromptCopied(true);
                if (promptCopiedTimer.current) window.clearTimeout(promptCopiedTimer.current);
                promptCopiedTimer.current = window.setTimeout(() => setPromptCopied(false), 1600);
              } catch {
                onCopyToast('클립보드 복사에 실패했습니다.');
              }
            }}
          />
        ) : tab === '제출 현황' ? <SubmissionQueue connected={apiConnected} refresh={onRefreshCatalog} />
          : tab === '부품 호환성 규칙' ? (
          <div className="sandbox-col sandbox-panel">
            {selector}
            <Rules category={category} showAll={showAll} toggle={() => setShowAll(!showAll)} />
            <div className="sandbox-prompt-content">
              <strong>Blender AI 프롬프트 템플릿</strong>
              <pre>{getAiPromptTemplate(category)}</pre>
              <button className="top-btn" onClick={handleCopyPrompt}><Copy size={13} /> 프롬프트 복사</button>
            </div>
          </div>
        ) : (
        <div className="sandbox-body" inert={submitting}>
          <div className="sandbox-col left">
            <h3>1 · SFFWiki 문서 연동 (필수)</h3>
            {selector}
            <input className="text-input" aria-label="SFFWiki 문서 제목" placeholder="SFFWiki 문서 검색"
              maxLength={160} value={title} onChange={e => resetPage(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter' && title.trim()) void verify(title); }} />
            {!!suggestions.length && <div className="sandbox-suggestions">
              {suggestions.map(item => <button className="top-btn" key={item.wikiTitle + item.matchedId}
                onClick={() => verify(item.wikiTitle)}>{item.wikiTitle}</button>)}
            </div>}
            <button className="top-btn" disabled={!title.trim() || verifying} onClick={() => verify(title)}>
              {verifying ? '확인 중…' : '문서 존재 확인'}
            </button>
            {wikiError && <span role="alert">{wikiError}</span>}
            {page && (page.exists ? <div className="sandbox-message success">
              <span className="verdict-pill pass">{apiConnected ? '확인 완료' : '로컬 일치'}</span>
              <WikiLink url={page.wikiUrl} title={page.wikiTitle} />
              {page.hasExistingModel && <span className="verdict-pill warn">기존 3D 모델 교체</span>}
            </div> : <div className="sandbox-message failure" role="alert">
              모델링이 존재하는 제품은 반드시 SFFWiki 문서가 먼저 존재해야 합니다.
              {!apiConnected && <span>로컬 목록에 없습니다. 연결 후 다시 확인하세요.</span>}
              {isSafeHttpUrl(page.createUrl) && <a className="top-btn" target="_blank" rel="noopener noreferrer"
                href={page.createUrl}>SFFWiki에 새 문서 만들기 ↗</a>}
            </div>)}
            <h3>2 · .glb 파일 선택 & 자동 호환성 검수</h3>
            <div className="field-group">
              <span>목표 치수 (mm · ±5mm · 로컬 수정 가능)</span>
              <div className="sandbox-dim-row">
                <input
                  type="number"
                  className="text-input"
                  placeholder="W"
                  min={1}
                  max={1000}
                  value={manualW}
                  onChange={(e) => setManualW(e.target.value)}
                />
                <input
                  type="number"
                  className="text-input"
                  placeholder="H"
                  min={1}
                  max={1000}
                  value={manualH}
                  onChange={(e) => setManualH(e.target.value)}
                />
                <input
                  type="number"
                  className="text-input"
                  placeholder="D"
                  min={1}
                  max={1000}
                  value={manualD}
                  onChange={(e) => setManualD(e.target.value)}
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
                제출 전까지 로컬 검수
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

          </div>

          {/* RIGHT COLUMN: Automated Checklist & Live Mount Preview */}
          <div className="sandbox-col right">
            <DatumGuideViewport
              category={category}
              modelRoot={previewActive ? null : report?.sceneRoot ?? null}
            />
            {validating ? (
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
            )}
            <h3>3 · SFFWiki 서버 직접 제출</h3>
            <div className="sandbox-row">
              <label className="field-group">작성자 (선택)
                <input className="text-input" value={author} maxLength={80} onChange={e => setAuthor(e.target.value)} />
              </label>
              <label className="field-group">라이선스
                <select value={license} onChange={e => setLicense(e.target.value)}>
                  {['CC-BY-4.0', 'CC0-1.0', 'SFFWIKI-COMMUNITY'].map(l => <option key={l}>{l}</option>)}
                </select>
              </label>
            </div>
            <label className="field-group">제작/수정 메모 (선택)
              <textarea className="text-input" maxLength={2000} value={note} onChange={e => setNote(e.target.value)} />
            </label>
            <div className="sandbox-row">
              <button className="top-btn primary" disabled={!!hint} onClick={submit}>SFFWiki에 3D 모델 제출</button>
              <span aria-live="polite">{hint}</span>
            </div>
            {submitError && <div className="sandbox-message failure" role="alert">{submitError}</div>}
            {submitted && <div className="sandbox-message success" role="status">
              제출 완료 · {submitted.id} · 검수 대기
              <button className="top-btn" onClick={() => setTab('제출 현황')}>제출 현황 보기</button>
            </div>}
          </div>
        </div>)}
      </div>
    </div>
  );
}

function DatumGuideViewport({ category, modelRoot }: {
  category: SandboxAssetCategory;
  modelRoot: Object3D | null;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [guidesOn, setGuidesOn] = useState(true);
  const [psuForm, setPsuForm] = useState<PsuGuideForm>('both');
  useEffect(() => {
    const el = hostRef.current;
    if (!el) return undefined;
    return mountDatumPreview(el, { category, enabled: guidesOn, psuForm, modelRoot });
  }, [category, guidesOn, psuForm, modelRoot]);
  return (
    <div className="sandbox-datum-view" ref={hostRef} role="img" aria-label="v2 데이텀 가이드 뷰포트">
      <div className="sandbox-datum-toolbar">
        <button type="button" className="top-btn" aria-pressed={guidesOn} onClick={() => setGuidesOn((on) => !on)}>
          v2 데이텀 가이드
        </button>
        {category === 'psu' && (['sfx', 'atx', 'both'] as const).map((id) => (
          <button
            type="button"
            key={id}
            className="top-btn"
            aria-pressed={psuForm === id}
            onClick={() => setPsuForm(id)}
          >
            {id === 'both' ? '둘 다' : id.toUpperCase()}
          </button>
        ))}
      </div>
      <div className="sandbox-datum-legend">
        <span>+X</span>
        <span>+Y 상단</span>
        <span>+Z 전면</span>
        <span>-X 창/좌측</span>
      </div>
    </div>
  );
}

function ModelingPromptPanel({
  selector, category, prompt, name, onName, width, depth, height, onWidth, onDepth, onHeight,
  notes, onNotes, iface, onIface, copied, onCopy,
}: {
  selector: ReactNode;
  category: SandboxAssetCategory;
  prompt: string;
  name: string;
  onName: (value: string) => void;
  width: string;
  depth: string;
  height: string;
  onWidth: (value: string) => void;
  onDepth: (value: string) => void;
  onHeight: (value: string) => void;
  notes: string;
  onNotes: (value: string) => void;
  iface: string;
  onIface: (value: string) => void;
  copied: boolean;
  onCopy: () => void;
}) {
  return (
    <div className="sandbox-col sandbox-panel">
      {selector}
      <label className="field-group">제품명 (선택)
        <input className="text-input" aria-label="제품명" maxLength={160} value={name}
          onChange={(e) => onName(e.target.value)} />
      </label>
      <div className="field-group">
        <span>치수 W × D × H (mm, 선택)</span>
        <div className="sandbox-dim-row">
          <input className="text-input" aria-label="프롬프트 폭 mm" placeholder="W" type="number" min={1} value={width}
            onChange={(e) => onWidth(e.target.value)} />
          <input className="text-input" aria-label="프롬프트 깊이 mm" placeholder="D" type="number" min={1} value={depth}
            onChange={(e) => onDepth(e.target.value)} />
          <input className="text-input" aria-label="프롬프트 높이 mm" placeholder="H" type="number" min={1} value={height}
            onChange={(e) => onHeight(e.target.value)} />
        </div>
      </div>
      {category === 'psu' && (
        <label className="field-group">mountInterface
          <select aria-label="PSU mountInterface" value={iface} onChange={(e) => onIface(e.target.value)}>
            <option value="psu.sfx.v1">psu.sfx.v1</option>
            <option value="psu.atx.v1">psu.atx.v1</option>
            <option value="psu.flex_atx.v1">psu.flex_atx.v1</option>
          </select>
        </label>
      )}
      <label className="field-group">메모 (선택)
        <textarea className="text-input" aria-label="모델링 메모" maxLength={2000} value={notes}
          onChange={(e) => onNotes(e.target.value)} />
      </label>
      <pre aria-label="표준 모델링 프롬프트 미리보기">{prompt}</pre>
      <textarea readOnly className="text-input sandbox-prompt-editor" aria-label="표준 모델링 프롬프트" value={prompt} />
      <button type="button" className={copied ? 'top-btn copied' : 'top-btn'} aria-pressed={copied} onClick={onCopy}>
        <Copy size={13} /> {copied ? '복사됨' : '프롬프트 복사'}
      </button>
    </div>
  );
}

function wikiLink(title: string) {
  return 'https://sffwiki.org/index.php/' + encodeURIComponent(title.replaceAll(' ', '_'));
}

function WikiLink({ url, title }: { url?: string | null; title: string }) {
  return isSafeHttpUrl(url)
    ? <a href={url} target="_blank" rel="noopener noreferrer">{title} ↗</a>
    : <span>{title}</span>;
}

function Rules({ category, showAll, toggle }: {
  category: SandboxAssetCategory; showAll: boolean; toggle: () => void;
}) {
  const { coordinateSystem: axes, matingRelationships, standardMaterialPrefixes, socketFanExtrasSchema: fan } = ASSET_COMPAT_RULES;
  const rule = SANDBOX_CATEGORY_BUDGETS[category];
  const relationships = matingRelationships.filter(r =>
    showAll || r.childCategory === category || r.parentCategory === category);
  return <>
    <h3>공통 좌표계 규약 · v{ASSET_COMPAT_RULES.specVersion}</h3>
    <div>{axes.upAxis} Up · {axes.frontAxis} 전면 · {axes.windowSideAxis} 창 · {axes.unit} · {axes.handedness} · {axes.winding} · 음수 스케일 금지</div>
    <h3>{rule.label} 원점 (0, 0, 0) 및 방향축</h3>
    <div>{rule.originSummary} · {rule.orientationSummary} · 장착 회전 없음 (원점 = mate_primary)</div>
    <div>mountInterface · {(rule.mountInterfaces ?? [rule.mountInterface]).join(' / ')}</div>
    <div className={rule.requiredNodes.length ? 'sandbox-message failure' : ''}>
      <strong>필수 Empty 노드{rule.requiredNodes.length > 0 && ' · 누락 시 업로드 불가'}</strong>
      {' '}{rule.requiredNodes.join(', ') || '없음'}
    </div>
    <div>선택 포트 노드 · {rule.optionalNodes.join(', ') || '없음'}</div>
    <div className="sandbox-row">
      <h3>부품 간 결착 관계</h3>
      <button className="top-btn" onClick={toggle}>{showAll ? '선택 카테고리만' : '전체 관계 보기'}</button>
    </div>
    <table>
      <thead><tr><th>부품</th><th>기준점 (mate_primary)</th><th>장착 대상 (socket_*)</th><th>인터페이스</th></tr></thead>
      <tbody>{relationships.map(r =>
        <tr key={r.childCategory + r.parentNode}>
          <td>{r.childCategory}</td><td>{r.childOrigin}</td><td>{r.parentCategory} / {r.parentNode}</td><td>{r.mountInterface}</td>
        </tr>)}</tbody>
    </table>
    {category === 'case' && <div className="sandbox-prompt-content">
      <strong>socket_* extras 예시 (6-DoF Empty: translation + rotation)</strong>
      <pre>{JSON.stringify({ role: 'socket', mountInterface: ASSET_COMPAT_RULES.mountInterfaces.fan,
        exclusiveGroup: 'optional', followPartPrefix: 'S04', spineFactor: 0, extraTravel: [0, 0.025, 0] }, null, 2)}</pre>
      팬 소켓의 선택 메타데이터 · zone {fan.zones.join(' / ')} · default_dir {fan.defaultDirs.join(' / ')} ·
      max_thickness_mm &gt; 0 · rad_support_mm {fan.radSupportMm.join(' / ')}
    </div>}
    <h3>표준 SFF_* PBR 재질 프리픽스</h3>
    <div>{standardMaterialPrefixes.join(' · ')}</div>
    <div className="sandbox-metrics-grid">
      <div className="sandbox-metric-card"><span>삼각형 권장 / 상한</span><strong>{rule.recTris} / {rule.maxTris}</strong></div>
      <div className="sandbox-metric-card"><span>용량 목표 / 검수 상한</span><strong>{fmtBytes(rule.targetBytes)} / {fmtBytes(rule.warnBytes)}</strong></div>
      <div className="sandbox-metric-card"><span>텍스처 권장</span><strong>≤ {rule.maxTexPx}px</strong></div>
    </div>
  </>;
}

const statuses = { pending: '대기 중', approved: '승인됨', rejected: '반려됨' } as const;

function SubmissionQueue({ connected, refresh }: {
  connected: boolean; refresh: ModelSandboxModalProps['onRefreshCatalog'];
}) {
  const [filter, setFilter] = useState<SubmissionStatus | ''>('approved');
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [items, setItems] = useState<ModelSubmission[]>([]);
  const [total, setTotal] = useState(0);
  const isAdminUrl = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('admin') === '1';
  const [admin, setAdmin] = useState(isAdminUrl);
  const [token, setToken] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const limit = 20;
  const reload = () => setRevision(n => n + 1);

  useEffect(() => {
    if (!connected) return;
    if ((filter === 'pending' || filter === 'rejected') && !token.trim()) {
      setItems([]);
      setTotal(0);
      setError('대기/반려 목록 조회에는 관리자 토큰이 필요합니다.');
      return;
    }
    const controller = new AbortController();
    setError('');
    setItems([]);
    listModelSubmissions(
      { status: filter || undefined, offset, limit },
      controller.signal,
      token.trim() || undefined
    )
      .then(result => {
        if (controller.signal.aborted) return;
        setItems(result.items);
        setTotal(result.total);
        if (offset && !result.items.length) setOffset(0);
      })
      .catch(err => { if (!controller.signal.aborted) setError(String(err)); });
    return () => controller.abort();
  }, [connected, filter, revision, offset, token]);

  async function review(id: string, action: 'approve' | 'reject') {
    setBusy(true);
    try {
      await reviewModelSubmission(id, action, token, note);
      setNote('');
      reload();
      if (action === 'approve') await refresh();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  if (!connected) return <div className="gallery-empty">API 연결 필요</div>;
  return <div className="sandbox-col sandbox-panel">
    <div className="sandbox-row">
      <select className="text-input" aria-label="제출 상태" value={filter} onChange={e => {
        setFilter(e.target.value as SubmissionStatus | '');
        setOffset(0);
      }}>
        <option value="approved">승인됨</option>
        {isAdminUrl && <option value="pending">검수 대기</option>}
        {isAdminUrl && <option value="rejected">반려됨</option>}
        {isAdminUrl && <option value="">전체</option>}
      </select>
      <button className="top-btn" onClick={reload}>새로고침</button>
      <span>총 {total}건</span>
    </div>
    {isAdminUrl && <details open={admin} onToggle={e => setAdmin(e.currentTarget.open)}>
      <summary>관리자 검수</summary>
      <div className="sandbox-row">
        <input className="text-input" type="password" autoComplete="off" placeholder="관리자 토큰"
          value={token} onChange={e => setToken(e.target.value)} />
        <input className="text-input" placeholder="검수 메모 (선택)" maxLength={1000}
          value={note} onChange={e => setNote(e.target.value)} />
      </div>
    </details>}
    {error && <div className="sandbox-message failure" role="alert">{error}</div>}
    {items.map(item => <article key={item.id}>
      <div className="sandbox-row">
        <strong>{item.fileName}</strong>
        <span>{SANDBOX_CATEGORY_BUDGETS[item.category].label}</span>
        <span className={'verdict-pill ' + (item.status === 'pending' ? 'warn' : item.status === 'approved' ? 'pass' : 'fail')}>
          {statuses[item.status]}
        </span>
        <span className={'verdict-pill ' + item.validation.verdict}>{item.validation.verdict.toUpperCase()}</span>
      </div>
      <WikiLink title={item.wikiTitle} url={item.wikiUrl} />
      <div>{item.author || '익명'}{item.verifiedAuthor && ' (인증 계정)'} · {new Date(item.createdAt).toLocaleString('ko-KR')} · {item.validation.metrics.triangles.toLocaleString()} tris · {fmtBytes(item.fileSizeBytes)}</div>
      {item.reviewNote && <div>검수 메모 · {item.reviewNote}</div>}
      {admin && item.status === 'pending' && <div className="sandbox-row">
        <button className="top-btn primary" disabled={!token || busy} onClick={() => review(item.id, 'approve')}>승인</button>
        <button className="top-btn" disabled={!token || busy} onClick={() => review(item.id, 'reject')}>반려</button>
      </div>}
    </article>)}
    {total > limit && <div className="sandbox-row">
      <button className="top-btn" disabled={!offset} onClick={() => setOffset(offset - limit)}>이전</button>
      <button className="top-btn" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>다음</button>
    </div>}
  </div>;
}
