import { Check, Inbox, LoaderCircle, RefreshCw, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import {
  REQUEST_TIMEOUT_CODE, StudioApiError, listModelSubmissions, reviewModelSubmission,
  type ModelSubmission, type StudioAuthStatus, type SubmissionStatus,
} from '../../api/studioApi';
import { translateSandboxCategory, useI18n } from '../../i18n';
import { WikiLink } from './ExistingModelSection';
import { SubmissionStatusPill } from './SubmissionStatusPill';
import { fmtBytes, isAdminUrl } from './sandboxUtils';

type Filter = SubmissionStatus | '';
type ReviewAction = 'approve' | 'reject';

const PAGE_SIZE = 20;

/** True when the server may have finished the review even though no answer arrived. */
function isUnconfirmed(err: unknown): boolean {
  return !(err instanceof StudioApiError) || err.code === REQUEST_TIMEOUT_CODE ||
    err.status === 502 || err.status === 504;
}

/** Public list of approved models, plus the review queue for administrators.
 *
 * A logged-in wiki administrator reviews with the browser session. `?admin=1` keeps the
 * admin-token form for when no such session is available. */
export function SubmissionQueue({ connected, refresh, auth, onRefreshAuth }: {
  connected: boolean;
  refresh: () => void | Promise<void>;
  auth?: StudioAuthStatus | null;
  onRefreshAuth?: () => void | Promise<void>;
}) {
  const { locale, t } = useI18n();
  const sessionAdmin = !!auth?.isAdmin;
  const tokenAdmin = isAdminUrl();
  const canFilter = sessionAdmin || tokenAdmin;
  /** Null until the user picks one, so an administrator recognized late still lands on the queue. */
  const [picked, setPicked] = useState<Filter | null>(null);
  const filter: Filter = canFilter && picked !== null ? picked : sessionAdmin ? 'pending' : 'approved';
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [items, setItems] = useState<ModelSubmission[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(connected);
  const [tokenFormOpen, setTokenFormOpen] = useState(!sessionAdmin);
  const [tokenInput, setTokenInput] = useState('');
  /** The applied token. Typing never sends anything; only applying does. */
  const [token, setToken] = useState('');
  const currentToken = useRef(token);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<{ id: string; action: ReviewAction } | null>(null);
  const [error, setError] = useState('');
  /** Outcome of the last review. Unlike `error`, it stays while the list reloads. */
  const [notice, setNotice] = useState<{ tone: 'warn' | 'success'; text: string } | null>(null);
  const [conflict, setConflict] = useState<{ id: string; message: string; candidates: readonly string[] } | null>(null);
  const reload = () => setRevision(n => n + 1);
  // The approved list is public, so the token neither goes with it nor reloads it.
  const listToken = filter === 'approved' ? '' : token;
  const canReview = sessionAdmin || !!token;
  const privateList = filter === 'pending' || filter === 'rejected';
  const locked = privateList && !listToken && !sessionAdmin;
  /** The part of the login state that decides what the server returns for this filter. */
  const listAsSession = sessionAdmin && filter !== 'approved' && !listToken;
  const refreshAuthRef = useRef(onRefreshAuth);
  refreshAuthRef.current = onRefreshAuth;

  function clearReview() {
    setNotice(null);
    setConflict(null);
  }

  /** The session may have ended since the account was last checked. */
  function recheckSession(err: unknown, usedToken: string) {
    if (!usedToken && err instanceof StudioApiError && (err.status === 401 || err.status === 403)) {
      void refreshAuthRef.current?.();
    }
  }

  function applyToken(next: string) {
    currentToken.current = next;
    setToken(next);
    clearReview();
    if (filter === 'approved') return;
    setItems([]);
    setTotal(0);
    setOffset(0);
  }

  useEffect(() => {
    if (!connected) return;
    setItems([]);
    if (locked) {
      setTotal(0);
      setLoading(false);
      setError(t('sandbox.queue.adminTokenRequired'));
      return;
    }
    const controller = new AbortController();
    setError('');
    setLoading(true);
    listModelSubmissions(
      { status: filter || undefined, offset, limit: PAGE_SIZE },
      controller.signal,
      listToken || undefined
    )
      .then(result => {
        if (controller.signal.aborted) return;
        setItems(result.items);
        setTotal(result.total);
        setLoading(false);
        if (offset && !result.items.length) setOffset(0);
      })
      .catch(err => {
        if (controller.signal.aborted) return;
        setTotal(0);
        setLoading(false);
        setError(String(err));
        if (listAsSession) recheckSession(err, listToken);
      });
    return () => controller.abort();
  }, [connected, filter, revision, offset, listToken, listAsSession, locked, t]);

  async function review(item: ModelSubmission, action: ReviewAction, targetPartId?: string) {
    const usedToken = token;
    const file = item.fileName;
    let published = action === 'approve';
    setBusy({ id: item.id, action });
    setError('');
    clearReview();
    try {
      await reviewModelSubmission(item.id, action, usedToken, notes[item.id]?.trim() ?? '', targetPartId);
      setNotes(({ [item.id]: _sent, ...rest }) => rest);
      setNotice({
        tone: 'success',
        text: t(action === 'approve' ? 'sandbox.queue.approvedDone' : 'sandbox.queue.rejectedDone', { file }),
      });
      reload();
    } catch (err) {
      const unconfirmed = isUnconfirmed(err);
      published &&= unconfirmed;
      if (currentToken.current !== usedToken) return;
      if (unconfirmed) {
        setNotice({ tone: 'warn', text: t('sandbox.queue.reviewUnconfirmed', { file }) });
        reload();
      } else if (err instanceof StudioApiError && err.candidates.length) {
        setConflict({ id: item.id, message: err.message, candidates: err.candidates });
      } else if (err instanceof StudioApiError && err.status === 409) {
        setNotice({ tone: 'warn', text: t('sandbox.queue.reviewConflict', { file, message: err.message }) });
        reload();
      } else {
        setError(String(err));
        recheckSession(err, usedToken);
      }
    } finally {
      if (published) await refresh();
      setBusy(null);
    }
  }

  if (!connected) return <div className="gallery-empty">{t('sandbox.queue.apiRequired')}</div>;

  const actionIcon = (item: ModelSubmission, action: ReviewAction) =>
    busy?.id === item.id && busy.action === action ? <LoaderCircle size={14} className="sandbox-spin" />
      : action === 'approve' ? <Check size={14} /> : <X size={14} />;

  return <div className="sandbox-col sandbox-panel">
    <div className="sandbox-queue-bar">
      <select aria-label={t('sandbox.queue.statusAria')} value={filter} onChange={e => {
        setPicked(e.target.value as Filter);
        setOffset(0);
        clearReview();
      }}>
        {canFilter && <option value="pending">{t('sandbox.queue.filterPending')}</option>}
        <option value="approved">{t('sandbox.queue.status.approved')}</option>
        {canFilter && <option value="rejected">{t('sandbox.queue.status.rejected')}</option>}
        {canFilter && <option value="">{t('sandbox.queue.filterAll')}</option>}
      </select>
      <span className="gallery-count">{t('sandbox.queue.totalCount', { total })}</span>
      <button type="button" className="top-btn" onClick={() => { clearReview(); reload(); }}>
        <RefreshCw size={13} className={loading ? 'sandbox-spin' : undefined} />{t('common.refresh')}</button>
    </div>
    {tokenAdmin && <details open={tokenFormOpen} onToggle={e => setTokenFormOpen(e.currentTarget.open)}>
      <summary>{t('sandbox.queue.adminReview')}</summary>
      <form className="sandbox-row" onSubmit={e => {
        e.preventDefault();
        const next = tokenInput.trim();
        if (next === token) reload();
        else applyToken(next);
      }}>
        <input className="text-input" type="password" autoComplete="off" placeholder={t('sandbox.queue.adminTokenPlaceholder')}
          aria-label={t('sandbox.queue.adminTokenPlaceholder')} value={tokenInput} onChange={e => {
            setTokenInput(e.target.value);
            // Nothing loaded with the previous token stays on screen once it is being replaced.
            if (token && e.target.value.trim() !== token) applyToken('');
          }} />
        <button className="top-btn" type="submit">{t('sandbox.queue.adminTokenApply')}</button>
      </form>
    </details>}
    {notice && <div className={`sandbox-message ${notice.tone}`} role={notice.tone === 'warn' ? 'alert' : 'status'}>
      {notice.text}</div>}
    {error && <div className="sandbox-message failure" role="alert">{error}</div>}
    {!error && !items.length && <div className="sandbox-empty" role="status">
      {loading ? <LoaderCircle size={22} className="sandbox-spin" /> : <Inbox size={24} />}
      {loading ? t('common.loading') : t(`sandbox.queue.empty.${filter === '' || filter === 'draft' ? 'all' : filter}`)}
    </div>}
    {items.map(item => <article className="submission-card" key={item.id}>
      <header className="submission-head">
        <strong className="sandbox-filename">{item.fileName}</strong>
        <span className="submission-category">{translateSandboxCategory(item.category, locale)}</span>
        <SubmissionStatusPill status={item.status} />
        <span className={'verdict-pill ' + item.validation.verdict}>{item.validation.verdict.toUpperCase()}</span>
        <span className="submission-id">{t('sandbox.queue.idLabel')} <code>{item.id}</code></span>
      </header>
      <WikiLink title={item.wikiTitle} url={item.wikiUrl} />
      <div className="submission-meta">
        <div className="gallery-parts-chips" data-testid="submission-badges">
          <span>{item.submissionType === 'update' ? t('sandbox.queue.typeUpdate') : t('sandbox.queue.typeNew')}</span>
          <span>{item.sourceChannel === 'gpt_plugin' ? t('sandbox.queue.channelGpt')
            : item.sourceChannel === 'api_token' ? t('sandbox.queue.channelApiToken') : t('sandbox.queue.channelWeb')}</span>
          {item.wikiPageMissing && <span className="warn">{t('sandbox.queue.pageMissing')}</span>}
        </div>
        <div className="gallery-parts-chips">
          <span>{item.author || t('sandbox.queue.anonymous')}{item.verifiedAuthor && t('sandbox.queue.verifiedSuffix')}</span>
          <span>{new Date(item.createdAt).toLocaleString(locale === 'en' ? 'en-US' : 'ko-KR')}</span>
          <span>{t('sandbox.queue.triangles', { count: item.validation.metrics.triangles.toLocaleString() })}</span>
          <span>{fmtBytes(item.fileSizeBytes)}</span>
        </div>
      </div>
      {item.reviewNote && <div className="sandbox-submeta">{t('sandbox.queue.reviewNote', { note: item.reviewNote })}</div>}
      {canReview && item.status === 'pending' && <div className="submission-review">
        <input className="text-input" placeholder={t('sandbox.queue.reviewNotePlaceholder')} maxLength={1000}
          aria-label={t('sandbox.queue.reviewNoteAria', { file: item.fileName })} disabled={!!busy}
          value={notes[item.id] ?? ''} onChange={e => setNotes(prev => ({ ...prev, [item.id]: e.target.value }))} />
        <button type="button" className="top-btn approve" disabled={!!busy} onClick={() => review(item, 'approve')}>
          {actionIcon(item, 'approve')}{t('sandbox.queue.approve')}</button>
        <button type="button" className="top-btn danger" disabled={!!busy} onClick={() => review(item, 'reject')}>
          {actionIcon(item, 'reject')}{t('sandbox.queue.reject')}</button>
      </div>}
      {canReview && conflict?.id === item.id && <div className="sandbox-message warn" role="alert">
        <span>{conflict.message}</span>
        <div className="sandbox-row">
          {conflict.candidates.map(id => <button type="button" className="top-btn" key={id} disabled={!!busy}
            onClick={() => review(item, 'approve', id)}>{t('sandbox.queue.publishTo', { id })}</button>)}
        </div>
      </div>}
    </article>)}
    {total > PAGE_SIZE && <div className="sandbox-row submission-pager">
      <button type="button" className="top-btn" disabled={!offset} onClick={() => setOffset(offset - PAGE_SIZE)}>{t('common.previous')}</button>
      <span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.ceil(total / PAGE_SIZE)}</span>
      <button type="button" className="top-btn" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>{t('common.next')}</button>
    </div>}
  </div>;
}
