import { useSandboxAuth } from './useSandboxAuth';
import { uploadCapabilities } from './uploadCapabilities';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ACCEPTED_MODEL_EXTENSIONS, CONVERTIBLE_MODEL_EXTENSIONS, convertModelFile,
  modelFileExtension, searchWikiPages, submitCommunityModel, verifyWikiPage, StudioApiError,
  type ModelSubmission, type SubmissionType, type WikiPageVerification,
  type WikiSearchItem,
} from '../../api/studioApi';
import {
  MAX_SANDBOX_GLB_BYTES,
  SANDBOX_CATEGORY_BUDGETS,
  type SandboxAssetCategory,
  type TargetDimensionsMm,
  formatReportMarkdown,
  getAiPromptTemplate,
  validateGlbBuffer,
} from '../../engine/domain/glbValidator';
import { buildModelingPrompt } from '../../engine/domain/modelingPrompts';
import { translateSandboxCategory, useI18n } from '../../i18n';
import { MAX_CONVERT_BYTES, wikiLink } from './sandboxUtils';
import type { ModelSandboxModalProps } from './types';

export type SandboxTab = 'upload' | 'prompt' | 'rules' | 'queue' | 'tokens';

/** All state, effects and handlers of the model sandbox modal. */
export function useModelSandbox({
  open, apiConnected, onRefreshCatalog, cases, catalogParts, report, previewActive, sandboxRotDeg, sandboxOffsetMm,
  getKtx2Loader, onReportChange, onMountPreview, onCopyToast, onClose,
}: ModelSandboxModalProps) {
  const { locale, t } = useI18n();
  const [category, setCategory] = useState<SandboxAssetCategory>('cooler');
  const [tab, setTab] = useState<SandboxTab>('upload');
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
  const { auth, authLoading, authRefreshing, authError, refreshAuth, authHint } = useSandboxAuth(open, apiConnected);
  const {
    authRequired, verifiedUploader, canPublish, pendingUploader, anonymousUploader, queueUploader,
    canConvert, accountState,
  } = uploadCapabilities(auth);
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
        hasExistingModel: !!(category === 'aio_rad' && 'radiatorGlbUrl' in item ? item.radiatorGlbUrl : item.glbUrl),
        brand: 'brand' in item ? item.brand : '',
        specs: 'specs' in item ? item.specs : { dimensionsMm: item.dimensionsMm },
      });
    }
    return items;
  }, [cases, catalogParts, category, budget]);

  useEffect(() => {
    setSuggestions([]);
    if (!open || tab !== 'upload' || !title.trim() || page || verifying) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const items = apiConnected
          ? (await searchWikiPages(title.trim(), category, 12, controller.signal)).items
          : localItems.filter(i => i.wikiTitle.toLowerCase().includes(title.trim().toLowerCase()));
        if (!controller.signal.aborted) setSuggestions(items);
      } catch {
        if (!controller.signal.aborted) setWikiError(t('sandbox.hook.searchFailed'));
      }
    }, 220);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [open, title, category, page, verifying, apiConnected, localItems, tab, t]);

  // A report opened from elsewhere (`?preview=<id>`) brings its own category; follow it so the
  // report is not shown against, or mounted into, another category's socket.
  useEffect(() => {
    if (report && !selectedFile) setCategory(report.category);
  }, [report, selectedFile]);

  function resetSubmission() {
    setSubmitError('');
    setSubmitted(null);
  }

  function selectMode(value: SubmissionType) {
    setMode(value);
    resetSubmission();
  }

  function resetPage(value: string) {
    verification.current?.abort();
    setVerifying(false);
    setTitle(value);
    setPage(null);
    setWikiError('');
    resetSubmission();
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
        // A cooler page states the size of the waterblock, which says nothing about its radiator.
        const specs = category === 'aio_rad' ? {} : result.specs ?? {};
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

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  function computeTargetDims(): TargetDimensionsMm {
    const parsePos = (s: string): number | undefined => {
      const n = Number(s);
      return Number.isFinite(n) && n > 0 ? n : undefined;
    };
    return {
      widthMm: parsePos(manualW),
      heightMm: parsePos(manualH),
      depthMm: parsePos(manualD),
    };
  }

  async function handleFile(file: File) {
    convertRequest.current?.abort();
    resetSubmission();
    setError(null);
    setConvertInfo(null);
    setConverting(false);
    autoMountRef.current = false;
    lastFileRef.current = null;
    onReportChange(null);
    const ext = modelFileExtension(file.name);
    const convertible = (CONVERTIBLE_MODEL_EXTENSIONS as readonly string[]).includes(ext);
    if ((ext !== '.glb' && !convertible) || file.size > (convertible ? MAX_CONVERT_BYTES : MAX_SANDBOX_GLB_BYTES)) {
      setSelectedFile(null);
      setValidating(false);
      setError(t('sandbox.hook.fileLimitError', {
        maxMb: convertible ? 30 : MAX_SANDBOX_GLB_BYTES / 1024 ** 2,
        exts: ACCEPTED_MODEL_EXTENSIONS.join(', '),
      }));
      return;
    }
    if (!convertible) {
      setSelectedFile(file);
      return;
    }
    setSelectedFile(null);
    if (!apiConnected) {
      setError(t('sandbox.hook.offlineConvertError', { ext }));
      return;
    }
    if (auth && !canConvert) {
      setError(auth.authenticated ? t('sandbox.auth.cannotUpload') : t('sandbox.hook.convertLoginRequired', { ext }));
      return;
    }
    const controller = new AbortController();
    convertRequest.current = controller;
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
        : t('sandbox.hook.convertFailed', { message: err instanceof Error ? err.message : String(err) }));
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

  const pageUnavailable = !!page && !page.exists && !!page.reason?.includes('확인할 수 없습니다');
  const modeConflict = page && mode === 'new' && page.hasExistingModel ? t('sandbox.hook.switchToUpdateHint')
    : page && mode === 'update' && !page.hasExistingModel ? t('sandbox.hook.switchToNewHint') : '';
  const submitLabel = canPublish ? (mode === 'update' ? t('sandbox.hook.submitPublishUpdate') : t('sandbox.hook.submitPublishNew'))
    : queueUploader ? t('sandbox.hook.submitPending') : t('sandbox.hook.submitDefault');

  // The first unmet requirement determines both the button hint and whether submit can run.
  function submissionHint() {
    if (!apiConnected) return t('sandbox.queue.apiRequired');
    if (authHint) return authHint;
    if (!page) return t('sandbox.hook.needWikiVerify');
    if (pageUnavailable || (!page.exists && !authRequired)) return t('sandbox.hook.needWikiExists');
    if (modeConflict) return modeConflict;
    if (converting) return t('sandbox.hook.convertingHint');
    if (validating) return t('sandbox.hook.validatingHint');
    if (!lastFileRef.current || !report) return t('sandbox.hook.needGlb');
    if (!report.eligibleForSubmission || report.category !== category) return t('sandbox.hook.fixFails');
    return submitting ? t('sandbox.hook.submittingHint') : '';
  }
  const hint = submissionHint();

  async function submit() {
    const file = lastFileRef.current;
    if (hint || !file || !page) return;
    setSubmitting(true);
    resetSubmission();
    try {
      const result = await submitCommunityModel({
        file, category, wikiTitle: page.wikiTitle,
        // The server records the verified SFFWiki account; a free-form author is an unverified display
        // name for logged-out review-queue submissions and auth-off setups.
        author: verifiedUploader ? auth?.username ?? '' : anonymousUploader || !authRequired ? author.trim() : '',
        license,
        suggestedRotDeg: previewActive ? sandboxRotDeg : [0, 0, 0],
        suggestedOffsetMm: sandboxOffsetMm,
        submissionType: mode,
        sourceChannel: 'web_upload',
      });
      setSubmitted(result);
      if (result.status === 'approved') void onRefreshCatalog();
    } catch (err) {
      if (err instanceof StudioApiError && err.isAuthError) {
        setSubmitError(
          err.code === 'login_required' ? t('sandbox.hook.sessionExpired')
            : err.code === 'csrf_failed' ? t('sandbox.hook.csrfReload', { message: err.message })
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
        setSubmitError([err.message, ...details].join(' - '));
      } else setSubmitError(String(err));
    } finally {
      setSubmitting(false);
    }
  }

  async function copyText(text: string, onSuccess: () => void) {
    try {
      await navigator.clipboard.writeText(text);
      onSuccess();
    } catch {
      onCopyToast(t('common.clipboardFailed'));
    }
  }

  const handleCopyReport = async () => {
    if (report) await copyText(formatReportMarkdown(report), () => onCopyToast(t('sandbox.hook.reportCopied')));
  };

  const handleCopyPrompt = async () => copyText(getAiPromptTemplate(category), () => {
    onCopyToast(t('sandbox.hook.promptCopied', { label: translateSandboxCategory(category, locale) }));
  });

  const copyModelingPrompt = () => copyText(modelingPrompt, () => {
    setPromptCopied(true);
    if (promptCopiedTimer.current) window.clearTimeout(promptCopiedTimer.current);
    promptCopiedTimer.current = window.setTimeout(() => setPromptCopied(false), 1600);
  });

  return {
    category, setCategory, tab, setTab, title, suggestions, page, wikiError, verifying,
    author, setAuthor, license, setLicense, mode, setMode, converting, convertInfo,
    submitting, submitted, setSubmitted, submitError, setSubmitError,
    auth, authLoading, authRefreshing, authError, showAll, setShowAll, selectedFile,
    manualW, setManualW, manualH, setManualH, manualD, setManualD,
    dragOver, setDragOver, validating, error,
    promptName, setPromptName, promptW, setPromptW, promptD, setPromptD, promptH, setPromptH,
    promptNotes, setPromptNotes, promptIface, setPromptIface, promptCopied,
    fileInputRef, budget, targetTitle, promptDims, promptIfaceValue, modelingPrompt, localItems,
    authRequired, verifiedUploader, canPublish, pendingUploader, anonymousUploader, queueUploader,
    pageUnavailable, hint, submitLabel,
    accountState, selectMode, resetPage, verify, refreshAuth, handleFile, submit, handleCopyReport, handleCopyPrompt, copyModelingPrompt,
  };
}
