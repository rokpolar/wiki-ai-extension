import {
  ACCEPTED_MODEL_EXTENSIONS, CONVERTIBLE_MODEL_EXTENSIONS, convertModelFile, fetchStudioMe,
  listModelSubmissions, modelFileExtension, reviewModelSubmission, searchWikiPages, submitCommunityModel,
  verifyWikiPage, StudioApiError, type ModelSubmission, type StudioAuthStatus, type SubmissionStatus,
  type SubmissionType, type WikiPageVerification, type WikiSearchItem,
} from '../api/studioApi';
import { assetUrl } from '../engine/assetUrl';
import { isSafeHttpUrl } from '../utils/studioConfig';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { Object3D } from 'three';
import {
  AlertTriangle,
  Box,
  CheckCircle2,
  Copy,
  Download,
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
import { buildGptPluginPrompt, buildModelingPrompt } from '../engine/modelingPrompts';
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

const MAX_CONVERT_BYTES = 30 * 1024 * 1024;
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
  const [mode, setMode] = useState<SubmissionType>('new');
  const [converting, setConverting] = useState(false);
  const [convertInfo, setConvertInfo] = useState<{ from: string; autoMate: boolean } | null>(null);
  const autoMountRef = useRef(false);
  const convertRequest = useRef<AbortController | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState<ModelSubmission | null>(null);
  const [submitError, setSubmitError] = useState('');
  const [auth, setAuth] = useState<StudioAuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(false);
  const [authError, setAuthError] = useState('');
  const authRequest = useRef<AbortController | null>(null);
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
  // The selected product, its dimensions and the new/update mode flow into both prompts.
  const targetTitle = page?.wikiTitle || title.trim();
  const promptDims = {
    width: Number(promptW || manualW), depth: Number(promptD || manualD), height: Number(promptH || manualH),
  };
  const promptIfaceValue = category === 'psu' ? promptIface : undefined;
  const modelingPrompt = useMemo(() => buildModelingPrompt({
    category,
    productName: promptName.trim() || targetTitle,
    wikiTitle: targetTitle || undefined,
    dimensionsMm: promptDims,
    mountInterface: promptIfaceValue,
    notes: promptNotes,
    mode,
    existingModelNote: mode === 'update' && page?.existingGlbUrl ? `현재 등록된 GLB: ${page.existingGlbUrl}` : undefined,
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [category, promptName, targetTitle, promptW, promptD, promptH, manualW, manualD, manualH, promptNotes,
    promptIfaceValue, mode, page?.existingGlbUrl]);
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

  useEffect(() => () => { verification.current?.abort(); convertRequest.current?.abort(); }, []);
  useEffect(() => () => {
    if (promptCopiedTimer.current) window.clearTimeout(promptCopiedTimer.current);
  }, []);
  useEffect(() => { resetPage(''); }, [apiConnected]);

  async function refreshAuth() {
    authRequest.current?.abort();
    const controller = new AbortController();
    authRequest.current = controller;
    setAuthLoading(true);
    setAuthError('');
    try {
      const status = await fetchStudioMe(controller.signal);
      if (!controller.signal.aborted) setAuth(status);
    } catch (err) {
      if (controller.signal.aborted) return;
      setAuth(null);
      setAuthError('SFFWiki 로그인 상태를 확인하지 못했습니다.');
    } finally {
      if (!controller.signal.aborted) setAuthLoading(false);
    }
  }

  useEffect(() => {
    if (!open || !apiConnected) return;
    void refreshAuth();
    return () => authRequest.current?.abort();
  }, [open, apiConnected]);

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

  async function handleFile(file: File) {
    convertRequest.current?.abort();
    setSubmitted(null);
    setSubmitError('');
    setError(null);
    setConvertInfo(null);
    autoMountRef.current = false;
    lastFileRef.current = null;
    onReportChange(null);
    const ext = modelFileExtension(file.name);
    const convertible = (CONVERTIBLE_MODEL_EXTENSIONS as readonly string[]).includes(ext);
    if ((ext !== '.glb' && !convertible) || file.size > (convertible ? MAX_CONVERT_BYTES : MAX_SANDBOX_GLB_BYTES)) {
      setSelectedFile(null);
      setValidating(false);
      setError(`${convertible ? 30 : MAX_SANDBOX_GLB_BYTES / 1024 ** 2}MB 이하 ${ACCEPTED_MODEL_EXTENSIONS.join(' · ')} 파일만 검수할 수 있습니다.`);
      return;
    }
    if (!convertible) {
      setSelectedFile(file);
      return;
    }
    if (!apiConnected) {
      setSelectedFile(null);
      setError(`${ext} 파일은 SFFWiki 서버 연결 시 .glb로 자동 변환됩니다. 오프라인에서는 .glb만 검수할 수 있습니다.`);
      return;
    }
    const controller = new AbortController();
    convertRequest.current = controller;
    setSelectedFile(null);
    setConverting(true);
    try {
      const converted = await convertModelFile(file, category, promptIfaceValue, controller.signal);
      if (controller.signal.aborted) return;
      setConvertInfo({ from: converted.convertedFrom, autoMate: converted.autoMatePrimary });
      autoMountRef.current = true;
      setSelectedFile(converted.file);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof StudioApiError && err.isAuthError) void refreshAuth();
      setError(err instanceof StudioApiError && err.code === 'converter_unavailable'
        ? `${err.message}`
        : `자동 변환 실패: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      if (!controller.signal.aborted) setConverting(false);
    }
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
        // Converted files are mounted on the current case right away for a visual check.
        const mountTarget = SANDBOX_CATEGORY_BUDGETS[category].targetPartCategory;
        if (autoMountRef.current && mountTarget && !next.metrics.hasNegativeScale && next.verdict !== 'fail') {
          onMountPreview(mountTarget);
        }
        autoMountRef.current = false;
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

  const authRequired = auth?.authRequired !== false;
  const verifiedUploader = !!auth?.authenticated && auth.canUpload;
  // Approved members publish immediately; pending accounts submit to the review queue.
  const canPublish = !!auth?.canPublishImmediately;
  const pendingUploader = verifiedUploader && !canPublish && !!auth?.pending;
  const pageUnavailable = !!page && !page.exists && !!page.reason?.includes('확인할 수 없습니다');
  const modeConflict = page && mode === 'new' && page.hasExistingModel ? '기존 모델 수정 모드로 전환 필요'
    : page && mode === 'update' && !page.hasExistingModel ? '신규 모델 제출 모드로 전환 필요' : '';
  const submitLabel = canPublish ? (mode === 'update' ? '수정 모델 즉시 게시하기' : '즉시 게시하기')
    : pendingUploader ? '검수 제출하기' : 'SFFWiki에 3D 모델 제출';
  const authHint = !apiConnected ? '' : authLoading && !auth ? '로그인 상태 확인 중'
    : !auth ? 'SFFWiki 로그인 상태 확인 필요'
    : auth.canUpload ? ''
    : auth.authUnavailable ? 'SFFWiki 로그인 확인 불가'
    : !auth.authenticated ? 'SFFWiki 로그인 필요'
    : auth.blocked ? '차단된 SFFWiki 계정'
    : auth.pending ? 'SFFWiki 가입 승인 대기' : 'SFFWiki 로그인 필요';

  // A missing wiki page no longer blocks: approved members get an auto-created draft page and
  // pending accounts reach the review queue. Only an unreachable wiki (or no lookup yet) blocks.
  const hint = !apiConnected ? 'API 연결 필요' : authHint ? authHint
    : !page ? 'SFFWiki 문서 확인 필요' : pageUnavailable ? 'SFFWiki 문서 존재 확인 필요'
    : !page.exists && !authRequired ? 'SFFWiki 문서 존재 확인 필요'
    : modeConflict ? modeConflict
    : converting ? '.glb 변환 중' : validating ? '검수 중' : !lastFileRef.current || !report ? 'GLB 파일 선택 필요'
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
        file, category, wikiTitle: page.wikiTitle,
        // The server records the verified SFFWiki account; free-form author is only for auth-off setups.
        author: verifiedUploader ? auth?.username ?? '' : authRequired ? '' : author, license,
        suggestedRotDeg: previewActive ? sandboxRotDeg : [0, 0, 0],
        suggestedOffsetMm: sandboxOffsetMm,
        submissionType: mode,
        sourceChannel: 'web_upload',
      }));
    } catch (err) {
      if (err instanceof StudioApiError && err.isAuthError) {
        setSubmitError(
          err.code === 'login_required' ? '로그인 세션이 만료되었거나 로그인되어 있지 않습니다. SFFWiki에 다시 로그인한 뒤 "로그인 상태 다시 확인"을 눌러 주세요.'
            : err.code === 'csrf_failed' ? `${err.message} (페이지를 새로고침한 뒤 다시 시도해 주세요.)`
              : err.message,
        );
        void refreshAuth();
      } else if (err instanceof StudioApiError) {
        if (err.code === 'wiki_page_required') setPage({ ...page, exists: false, createUrl: err.createUrl });
        if (err.code === 'model_already_exists') {
          setPage({ ...page, hasExistingModel: true, existingGlbUrl: err.existingGlbUrl ?? page.existingGlbUrl });
        }
        if (err.code === 'existing_model_required') setPage({ ...page, hasExistingModel: false });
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
        <div className="sandbox-upload">
        <div className="sandbox-mode-bar" role="group" aria-label="작업 유형">
          {([['new', '신규 모델 제출'], ['update', '기존 모델 수정']] as const).map(([value, label]) =>
            <button key={value} type="button" className="top-btn" aria-pressed={mode === value}
              disabled={submitting} onClick={() => { setMode(value); setSubmitError(''); setSubmitted(null); }}>
              {label}
            </button>)}
          <span className="sandbox-mode-hint">
            {mode === 'new'
              ? '아직 3D 모델이 없는 제품에 새 모델을 등록합니다.'
              : '이미 3D 모델이 등록된 제품의 모델을 개선·교체합니다.'}
          </span>
        </div>
        <UploadMethods
          mode={mode}
          canPublish={Boolean(auth?.canPublishImmediately)}
          gptPrompt={buildGptPluginPrompt({
            category, wikiTitle: targetTitle || undefined, mode, dimensionsMm: promptDims,
            mountInterface: promptIfaceValue, canPublish: canPublish || !pendingUploader,
          })}
          codexPrompt={modelingPrompt}
          onCopyToast={onCopyToast}
          onOpenPromptTab={() => setTab('표준 모델링 프롬프트')}
        />
        <div className="sandbox-body" inert={submitting}>
          <div className="sandbox-col left">
            <h3>1 · SFFWiki 문서 연동 (필수)</h3>
            {selector}
            {mode === 'update' && <ExistingModelPicker
              items={localItems.filter(item => item.hasExistingModel)}
              onPick={wikiTitle => void verify(wikiTitle)}
            />}
            <input className="text-input" aria-label="SFFWiki 문서 제목"
              placeholder={mode === 'update' ? '3D 모델이 등록된 제품 검색' : 'SFFWiki 문서 검색 또는 새 제품명 입력'}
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
              {page.hasExistingModel && <span className="verdict-pill warn">3D 모델 등록됨</span>}
            </div> : !apiConnected || pageUnavailable || !authRequired ? <div className="sandbox-message failure" role="alert">
              {pageUnavailable ? page.reason : '모델링이 존재하는 제품은 반드시 SFFWiki 문서가 먼저 존재해야 합니다.'}
              {!apiConnected && <span>로컬 목록에 없습니다. 연결 후 다시 확인하세요.</span>}
              {isSafeHttpUrl(page.createUrl) && <a className="top-btn" target="_blank" rel="noopener noreferrer"
                href={page.createUrl}>SFFWiki에 새 문서 만들기 ↗</a>}
            </div> : <div className="sandbox-message warn" role="status" data-testid="missing-page-notice">
              <strong>{page.wikiTitle}</strong> 문서가 아직 SFFWiki에 없습니다.{' '}
              {canPublish
                ? '즉시 게시할 때 내 계정으로 최소 초안 문서가 자동 생성됩니다.'
                : pendingUploader
                  ? '검수 대기열로 접수되며, 관리자 승인 시 문서 생성이 안내됩니다.'
                  : '로그인하면 문서 자동 생성(승인 회원) 또는 검수 제출(승인 대기)로 진행할 수 있습니다.'}
              {isSafeHttpUrl(page.createUrl) && <a className="top-btn" target="_blank" rel="noopener noreferrer"
                href={page.createUrl}>직접 문서 만들기 ↗</a>}
            </div>)}
            {page && mode === 'new' && page.hasExistingModel && <div className="sandbox-message warn" role="alert"
              data-testid="mode-conflict">
              이미 3D 모델이 등록된 제품입니다. 신규 제출 대신 기존 모델을 수정해 주세요.
              <button type="button" className="top-btn" onClick={() => setMode('update')}>기존 모델 수정으로 전환</button>
            </div>}
            {page && mode === 'update' && !page.hasExistingModel && <div className="sandbox-message warn" role="alert"
              data-testid="mode-conflict">
              아직 3D 모델이 등록되지 않은 제품입니다.
              <button type="button" className="top-btn" onClick={() => setMode('new')}>신규 모델 제출로 전환</button>
            </div>}
            {page && mode === 'update' && page.hasExistingModel && <ExistingModelCard page={page}
              dims={[manualW, manualH, manualD]} />}
            <h3>2 · 모델 파일 선택 & 자동 호환성 검수</h3>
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
              <strong>{converting ? '.glb로 자동 변환 중…' : '모델 파일을 드래그하거나 클릭해 선택'}</strong>
              <span>
                {ACCEPTED_MODEL_EXTENSIONS.join(' · ')} · 변환용 파일 최대 {MAX_CONVERT_BYTES / 1024 ** 2} MiB · .glb가 아니면 서버에서 .glb로 자동 변환 ·
                권장 ≤{budget.recTris.toLocaleString()} tris · 목표 ≤{fmtBytes(budget.targetBytes)}
              </span>
              <input
                ref={fileInputRef}
                type="file"
                accept={ACCEPTED_MODEL_EXTENSIONS.join(',')}
                style={{ display: 'none' }}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleFile(f);
                  e.target.value = '';
                }}
              />
            </div>

            {convertInfo && (
              <div className="sandbox-message success" role="status" data-testid="convert-info">
                {convertInfo.from} → .glb 자동 변환 완료
                {convertInfo.autoMate ? ' · mate_primary Empty를 원점에 자동 추가했습니다 (원점·방향을 확인하세요)' : ''}
              </div>
            )}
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
            <h3>3 · {canPublish ? 'SFFWiki 즉시 게시' : 'SFFWiki 서버 제출'}</h3>
            {apiConnected && <AuthBanner auth={auth} loading={authLoading} error={authError}
              onRefresh={() => void refreshAuth()} />}
            <div className="sandbox-row">
              {verifiedUploader ? <div className="field-group">작성자
                <output className="text-input" aria-label="작성자" data-testid="verified-author">
                  {auth?.username} (SFFWiki 인증 계정)
                </output>
              </div> : !authRequired ? <label className="field-group">작성자 (선택)
                <input className="text-input" value={author} maxLength={80} onChange={e => setAuthor(e.target.value)} />
              </label> : null}
              <label className="field-group">라이선스
                <select value={license} onChange={e => setLicense(e.target.value)}>
                  {['CC-BY-4.0', 'CC0-1.0', 'SFFWIKI-COMMUNITY'].map(l => <option key={l}>{l}</option>)}
                </select>
              </label>
            </div>
            <div className="sandbox-row">
              <button className="top-btn primary" disabled={!!hint} onClick={submit}>{submitLabel}</button>
              <span aria-live="polite">{hint}</span>
            </div>
            {submitError && <div className="sandbox-message failure" role="alert">{submitError}</div>}
            {submitted && <div className="sandbox-message success" role="status">
              {submitted.status === 'approved'
                ? <>게시 완료 · {submitted.id} · Studio 카탈로그와 위키 3D 턴테이블에 반영되었습니다</>
                : <>제출 완료 · {submitted.id} · 검수 대기</>}
              <button className="top-btn" onClick={() => setTab('제출 현황')}>제출 현황 보기</button>
            </div>}
          </div>
        </div>
        </div>)}
      </div>
    </div>
  );
}

const DEFAULT_LOGIN_URL = 'https://sffwiki.org/index.php?title=Special:UserLogin';
const DEFAULT_SIGNUP_URL = 'https://sffwiki.org/index.php?title=Special:CreateAccount';

function AuthBanner({ auth, loading, error, onRefresh }: {
  auth: StudioAuthStatus | null;
  loading: boolean;
  error: string;
  onRefresh: () => void;
}) {
  const loginUrl = auth?.loginUrl && isSafeHttpUrl(auth.loginUrl) ? auth.loginUrl : DEFAULT_LOGIN_URL;
  const signupUrl = auth?.signupUrl && isSafeHttpUrl(auth.signupUrl) ? auth.signupUrl : DEFAULT_SIGNUP_URL;
  const refresh = <button type="button" className="top-btn" disabled={loading} onClick={onRefresh}>
    {loading ? '확인 중…' : '로그인 상태 다시 확인'}
  </button>;
  const links = <>
    <a className="top-btn" href={loginUrl} target="_blank" rel="noopener noreferrer">SFFWiki 로그인 ↗</a>
    <a className="top-btn" href={signupUrl} target="_blank" rel="noopener noreferrer">회원가입 ↗</a>
  </>;
  let tone = 'failure';
  let body: ReactNode;
  if (!auth) {
    body = loading ? 'SFFWiki 로그인 상태를 확인하는 중입니다…' : error || 'SFFWiki 로그인 상태를 확인하지 못했습니다.';
  } else if (auth.authenticated && auth.canPublishImmediately) {
    tone = 'success';
    body = <>SFFWiki 인증 계정 (<strong>{auth.username}</strong>) — 검증 통과 시 즉시 게시됩니다(위키 문서가 없으면 자동 생성).</>;
  } else if (auth.authenticated && auth.canUpload && auth.pending) {
    tone = 'warn';
    body = <>승인 대기(<code>pending</code>) 계정 (<strong>{auth.username}</strong>) — 검수 제출만 가능합니다(관리자 승인 후 공개).
      DCinside <strong>upza</strong> 갤러리 가입 신청이 승인되면 즉시 게시할 수 있습니다.</>;
  } else if (auth.canUpload) {
    return null;
  } else if (auth.authUnavailable) {
    body = 'SFFWiki 로그인 상태를 확인할 수 없습니다. 잠시 후 다시 확인해 주세요.';
  } else if (!auth.authenticated) {
    body = <>3D 모델을 업로드하려면 <strong>SFFWiki 로그인</strong>이 필요합니다. 로그인(또는 가입) 후 이 창에서 로그인 상태를 다시 확인해 주세요.</>;
  } else if (auth.blocked) {
    body = <><strong>{auth.username}</strong> 계정은 차단되어 3D 모델을 업로드할 수 없습니다.</>;
  } else {
    body = '이 계정으로는 업로드할 수 없습니다.';
  }
  const showLinks = !auth || !auth.authenticated;
  return <div className={`sandbox-message ${tone}`} role={tone === 'success' ? 'status' : 'alert'}
    data-testid="studio-auth-banner">
    <span>{body}</span>
    <div className="sandbox-row">{showLinks && links}{refresh}</div>
  </div>;
}

function copyText(text: string, onCopyToast: (msg: string) => void, done: string) {
  navigator.clipboard.writeText(text).then(
    () => onCopyToast(done),
    () => onCopyToast('클립보드 복사에 실패했습니다.'),
  );
}

function UploadMethods({ mode, canPublish, gptPrompt, codexPrompt, onCopyToast, onOpenPromptTab }: {
  mode: SubmissionType;
  canPublish: boolean;
  gptPrompt: string;
  codexPrompt: string;
  onCopyToast: (msg: string) => void;
  onOpenPromptTab: () => void;
}) {
  const action = mode === 'update' ? '수정' : '생성';
  return <div className="sandbox-methods" data-testid="upload-methods">
    <section className="sandbox-method">
      <strong>방법 1 · SFFWiki GPT 플러그인 (생성 ~ {canPublish ? '게시' : '검수 제출'} 일괄 진행)</strong>
      <ol>
        <li>승인된 SFFWiki 계정으로 ChatGPT의 SFFWiki 플러그인을 연결합니다.</li>
        <li>아래 요청 문구를 붙여넣으면 GPT가 모델을 {action}하고 4면 검수 시트로 확인합니다.</li>
        <li>{canPublish
          ? '검증을 통과하면 바로 게시됩니다 (승인 회원 · 위키 문서가 없으면 자동 생성).'
          : '승인 대기 계정은 검수 대기열로 제출되고 관리자 승인 후 공개됩니다.'}</li>
      </ol>
      <button type="button" className="top-btn" onClick={() => copyText(gptPrompt, onCopyToast,
        'ChatGPT 요청 문구를 복사했습니다.')}>
        <Copy size={13} /> ChatGPT 요청 문구 복사
      </button>
    </section>
    <section className="sandbox-method">
      <strong>방법 2 · Codex / AI 코딩 에이전트 프롬프트 → 파일 검수 &amp; 업로드</strong>
      <ol>
        <li>프롬프트를 복사해 Codex(또는 AI 코딩 에이전트)에 붙여넣고 제품 사진·링크·자료{mode === 'update' ? '·기존 .glb' : ''}를 함께 줍니다.</li>
        <li>에이전트가 만든 build.py로 .glb(또는 .blend 등)를 생성합니다.</li>
        <li>아래에서 파일을 올려 데이텀 v2 검수·장착 프리뷰 후 제출합니다.</li>
      </ol>
      <div className="sandbox-row">
        <button type="button" className="top-btn" onClick={() => copyText(codexPrompt, onCopyToast,
          'Codex 모델링 프롬프트를 복사했습니다.')}>
          <Copy size={13} /> Codex 프롬프트 복사
        </button>
        <button type="button" className="top-btn" onClick={onOpenPromptTab}>프롬프트 보기·편집</button>
      </div>
    </section>
  </div>;
}

function ExistingModelPicker({ items, onPick }: { items: WikiSearchItem[]; onPick: (title: string) => void }) {
  if (!items.length) return <span className="sandbox-submeta">이 카테고리에 등록된 3D 모델이 없습니다. 위키 검색으로 찾아 주세요.</span>;
  return <div className="field-group" data-testid="existing-model-picker">
    <span>3D 모델이 등록된 제품 빠른 선택</span>
    <div className="sandbox-suggestions">
      {items.slice(0, 24).map(item => <button type="button" className="top-btn" key={item.wikiTitle + item.matchedId}
        onClick={() => onPick(item.wikiTitle)}>{item.wikiTitle}</button>)}
    </div>
  </div>;
}

function safeAsset(url?: string | null): string | null {
  if (!url) return null;
  try {
    return assetUrl(url);
  } catch {
    return null;
  }
}

function ExistingModelCard({ page, dims }: { page: WikiPageVerification; dims: string[] }) {
  const glb = safeAsset(page.existingGlbUrl);
  const preview = safeAsset(page.existingPreviewUrl);
  const size = dims.filter(Boolean).length ? `${dims.map(v => v || '?').join(' × ')} mm (W×H×D)` : '치수 정보 없음';
  return <div className="sandbox-existing-model" data-testid="existing-model">
    {preview ? <img src={preview} alt={`${page.wikiTitle} 현재 3D 모델 프리뷰`} loading="lazy" />
      : <div className="sandbox-existing-placeholder"><Box size={22} /></div>}
    <div>
      <strong>현재 등록된 3D 모델</strong>
      <span>{size}</span>
      {glb && <a className="top-btn" href={glb} download target="_blank" rel="noopener noreferrer">
        <Download size={13} /> 현재 .glb 다운로드
      </a>}
      <span className="sandbox-submeta">Codex 수정 작업에 현재 .glb를 함께 첨부하면 원점·소켓을 유지한 채 개선할 수 있습니다.</span>
    </div>
  </div>;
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
      <div className="gallery-parts-chips" data-testid="submission-badges">
        <span>{item.submissionType === 'update' ? '기존 모델 수정' : '신규'}</span>
        <span>{item.sourceChannel === 'gpt_plugin' ? 'GPT 플러그인' : '직접 업로드'}</span>
        {item.wikiPageMissing && <span className="warn">문서 미생성</span>}
      </div>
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
