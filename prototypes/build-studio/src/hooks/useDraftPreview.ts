import { timedSignal } from '../api/timedSignal';
import { useEffect, useRef, useState } from 'react';
import {
  REQUEST_TIMEOUT_CODE, StudioApiError, discardDraftSubmission, getSubmission, publishDraftSubmission,
  submissionFileUrl, type ModelSubmission,
} from '../api/studioApi';
import type { SandboxAssetCategory } from '../engine/domain/glbValidator';
import { useI18n, type TranslationKey } from '../i18n';

const PREVIEW_ID_RE = /^[A-Za-z0-9_-]{8,24}$/;
const DOWNLOAD_TIMEOUT_MS = 30000;

export function parsePreviewId(search: string): string | null {
  const id = new URLSearchParams(search).get('preview');
  return id && PREVIEW_ID_RE.test(id) ? id : null;
}

/** Downloads the draft GLB; the time limit covers the body as well as the response headers. */
async function downloadDraft(submission: ModelSubmission, signal: AbortSignal): Promise<File> {
  const download = timedSignal(signal, DOWNLOAD_TIMEOUT_MS);
  try {
    const response = await fetch(submissionFileUrl(submission.id), { credentials: 'include', signal: download.signal });
    if (!response.ok) {
      throw new StudioApiError(`${response.status} ${response.statusText}`, undefined, response.status);
    }
    return new File([await response.blob()], submission.fileName || 'draft.glb', { type: 'model/gltf-binary' });
  } finally {
    download.dispose();
  }
}

function clearPreviewParam() {
  const url = new URL(window.location.href);
  url.searchParams.delete('preview');
  window.history.replaceState(window.history.state, '', url);
}

export interface DraftPreviewOptions {
  /** The case is loaded and the initial catalog applied; both clear a mounted preview. */
  engineReady: boolean;
  publishedCases?: readonly { id: string; glbUrl?: string | null }[] | null;
  onPreviewModel: (file: File, category: SandboxAssetCategory, isCancelled: () => boolean) => Promise<void>;
  onExitPreview: () => void;
  onRefreshCatalog?: () => unknown;
  showToast: (msg: string) => void;
}

export interface DraftPreview {
  /** The URL has a `preview` parameter, valid or not, and the banner has not been closed. */
  active: boolean;
  previewId: string | null;
  draftSubmission: ModelSubmission | null;
  loading: boolean;
  busy: boolean;
  error: string | null;
  publishDraft: (note?: string) => Promise<void>;
  discardDraft: () => Promise<void>;
  closePreview: () => void;
}

/** `?preview=<submission id>`: shows a private draft in the studio so its author can publish or discard it. */
export function useDraftPreview(options: DraftPreviewOptions): DraftPreview {
  const { t } = useI18n();
  const [previewId, setPreviewId] = useState(() => parsePreviewId(window.location.search));
  const [invalidLink, setInvalidLink] = useState(
    () => previewId === null && new URLSearchParams(window.location.search).has('preview'),
  );
  const [draftSubmission, setDraftSubmission] = useState<ModelSubmission | null>(null);
  const [loading, setLoading] = useState(previewId !== null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Switching cases toggles engineReady again; the draft must only be fetched the first time.
  const [started, setStarted] = useState(false);
  if (options.engineReady && !started) setStarted(true);
  // The load outlives many renders, so it always calls the current handlers.
  const latest = useRef({ options, t });
  latest.current = { options, t };
  const loadAbortRef = useRef<AbortController | null>(null);
  /** Stops the load synchronously; effect cleanup alone only runs once React commits. */
  const cancelLoad = () => {
    loadAbortRef.current?.abort();
    loadAbortRef.current = null;
  };

  const describeError = (err: unknown, fallback: TranslationKey) => {
    const { t: translate } = latest.current;
    if (err instanceof StudioApiError) {
      if (err.status === 401 || (err.status === 403 && err.code !== 'csrf_failed' && err.code !== 'account_blocked')) {
        return translate('draftPreview.loginRequired');
      }
      if (err.status === 404) return translate('draftPreview.notFound');
    }
    const timedOut = (err as Error | null)?.name === 'AbortError' ||
      (err instanceof StudioApiError && err.code === REQUEST_TIMEOUT_CODE);
    if (fallback === 'draftPreview.loadFailed' && timedOut) {
      return translate('draftPreview.timeout');
    }
    return translate(fallback, { message: err instanceof Error ? err.message : String(err) });
  };

  useEffect(() => {
    if (!previewId || !started) return;
    const controller = new AbortController();
    const { signal } = controller;
    loadAbortRef.current = controller;
    const isStale = () => signal.aborted;
    setLoading(true);
    setError(null);
    const load = async () => {
      try {
        const submission = await getSubmission(previewId, signal);
        if (isStale()) return;
        const published = publishedCaseId(submission, latest.current.options.publishedCases);
        if (published) {
          const url = new URL(window.location.href);
          url.searchParams.delete('preview');
          url.searchParams.set('case', published);
          window.location.replace(url.href);
          return;
        }
        setDraftSubmission(submission);
        const file = await downloadDraft(submission, signal);
        if (isStale()) return;
        await latest.current.options.onPreviewModel(file, submission.category, isStale);
      } catch (err) {
        if (!isStale()) setError(describeError(err, 'draftPreview.loadFailed'));
      } finally {
        if (!isStale()) setLoading(false);
      }
    };
    void load();
    return cancelLoad;
  }, [previewId, started]);

  const closePreview = () => {
    cancelLoad();
    clearPreviewParam();
    setPreviewId(null);
    setInvalidLink(false);
    setDraftSubmission(null);
    setLoading(false);
    setError(null);
    latest.current.options.onExitPreview();
  };

  const run = async (action: (id: string) => Promise<string>) => {
    if (!previewId || busy) return;
    setBusy(true);
    setError(null);
    try {
      const message = await action(previewId);
      closePreview();
      latest.current.options.showToast(message);
    } catch (err) {
      setError(describeError(err, 'draftPreview.actionFailed'));
    } finally {
      setBusy(false);
    }
  };

  const publishDraft = (note?: string) => run(async (id) => {
    const published = await publishDraftSubmission(id, note);
    void latest.current.options.onRefreshCatalog?.();
    return latest.current.t(
      published.status === 'approved' ? 'toast.draftPublished' : 'toast.draftQueued',
      { title: published.wikiTitle },
    );
  });

  const discardDraft = () => run(async (id) => {
    await discardDraftSubmission(id);
    return latest.current.t('toast.draftDiscarded');
  });

  return {
    active: previewId !== null || invalidLink,
    previewId, draftSubmission, loading, busy,
    error: invalidLink ? t('draftPreview.invalidLink') : error,
    publishDraft, discardDraft, closePreview,
  };
}

export function publishedCaseId(
  submission: Pick<ModelSubmission, 'category' | 'status' | 'publishedGlbUrl'>,
  cases: DraftPreviewOptions['publishedCases'],
) {
  if (submission.status !== 'approved' || submission.category !== 'case' || !submission.publishedGlbUrl) return;
  return cases?.find(item => item.glbUrl === submission.publishedGlbUrl)?.id;
}
