import { SubmissionStatusPill } from './SubmissionStatusPill';
import { useEffect, useRef, useState } from 'react';
import {
  REQUEST_TIMEOUT_CODE, StudioApiError, listModelSubmissions, reviewModelSubmission,
  type ModelSubmission, type SubmissionStatus,
} from '../../api/studioApi';
import { translateSandboxCategory, useI18n } from '../../i18n';
import { WikiLink } from './ExistingModelSection';
import { fmtBytes } from './sandboxUtils';

/** True when the server may have finished the review even though no answer arrived. */
function isUnconfirmed(err: unknown): boolean {
  return !(err instanceof StudioApiError) || err.code === REQUEST_TIMEOUT_CODE ||
    err.status === 502 || err.status === 504;
}

export function SubmissionQueue({ connected, refresh }: {
  connected: boolean; refresh: () => void | Promise<void>;
}) {
  const { locale, t } = useI18n();
  const [filter, setFilter] = useState<SubmissionStatus | ''>('approved');
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [items, setItems] = useState<ModelSubmission[]>([]);
  const [total, setTotal] = useState(0);
  const isAdminUrl = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('admin') === '1';
  const [admin, setAdmin] = useState(isAdminUrl);
  const [tokenInput, setTokenInput] = useState('');
  /** The applied token. Typing never sends anything; only applying does. */
  const [token, setToken] = useState('');
  const currentToken = useRef(token);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  /** Outcome of the last review. Unlike `error`, it stays while the list reloads. */
  const [notice, setNotice] = useState('');
  const [conflict, setConflict] = useState<{ id: string; message: string; candidates: readonly string[] } | null>(null);
  const limit = 20;
  const reload = () => setRevision(n => n + 1);
  // The approved list is public, so the token neither goes with it nor reloads it.
  const listToken = filter === 'approved' ? '' : token;

  function clearReview() {
    setNotice('');
    setConflict(null);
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
    if ((filter === 'pending' || filter === 'rejected') && !listToken) {
      setTotal(0);
      setError(t('sandbox.queue.adminTokenRequired'));
      return;
    }
    const controller = new AbortController();
    setError('');
    listModelSubmissions(
      { status: filter || undefined, offset, limit },
      controller.signal,
      listToken || undefined
    )
      .then(result => {
        if (controller.signal.aborted) return;
        setItems(result.items);
        setTotal(result.total);
        if (offset && !result.items.length) setOffset(0);
      })
      .catch(err => { if (!controller.signal.aborted) setError(String(err)); });
    return () => controller.abort();
  }, [connected, filter, revision, offset, listToken, t]);

  async function review(item: ModelSubmission, action: 'approve' | 'reject', targetPartId?: string) {
    const usedToken = token;
    let published = action === 'approve';
    setBusy(true);
    setError('');
    clearReview();
    try {
      await reviewModelSubmission(item.id, action, usedToken, note, targetPartId);
      setNote('');
      reload();
    } catch (err) {
      const unconfirmed = isUnconfirmed(err);
      published &&= unconfirmed;
      if (currentToken.current !== usedToken) return;
      const file = item.fileName;
      if (unconfirmed) {
        setNotice(t('sandbox.queue.reviewUnconfirmed', { file }));
        reload();
      } else if (err instanceof StudioApiError && err.candidates.length) {
        setConflict({ id: item.id, message: err.message, candidates: err.candidates });
      } else if (err instanceof StudioApiError && err.status === 409) {
        setNotice(t('sandbox.queue.reviewConflict', { file, message: err.message }));
        reload();
      } else {
        setError(String(err));
      }
    } finally {
      if (published) await refresh();
      setBusy(false);
    }
  }

  if (!connected) return <div className="gallery-empty">{t('sandbox.queue.apiRequired')}</div>;
  return <div className="sandbox-col sandbox-panel">
    <div className="sandbox-row">
      <select className="text-input" aria-label={t('sandbox.queue.statusAria')} value={filter} onChange={e => {
        setFilter(e.target.value as SubmissionStatus | '');
        setOffset(0);
        clearReview();
      }}>
        <option value="approved">{t('sandbox.queue.status.approved')}</option>
        {isAdminUrl && <option value="pending">{t('sandbox.queue.filterPending')}</option>}
        {isAdminUrl && <option value="rejected">{t('sandbox.queue.status.rejected')}</option>}
        {isAdminUrl && <option value="">{t('sandbox.queue.filterAll')}</option>}
      </select>
      <button className="top-btn" onClick={() => { clearReview(); reload(); }}>{t('common.refresh')}</button>
      <span>{t('sandbox.queue.totalCount', { total })}</span>
    </div>
    {isAdminUrl && <details open={admin} onToggle={e => setAdmin(e.currentTarget.open)}>
      <summary>{t('sandbox.queue.adminReview')}</summary>
      <form className="sandbox-row" onSubmit={e => {
        e.preventDefault();
        const next = tokenInput.trim();
        if (next === token) reload();
        else applyToken(next);
      }}>
        <input className="text-input" type="password" autoComplete="off" placeholder={t('sandbox.queue.adminTokenPlaceholder')}
          value={tokenInput} onChange={e => {
            setTokenInput(e.target.value);
            // Nothing loaded with the previous token stays on screen once it is being replaced.
            if (token && e.target.value.trim() !== token) applyToken('');
          }} />
        <button className="top-btn" type="submit">{t('sandbox.queue.adminTokenApply')}</button>
      </form>
      <div className="sandbox-row">
        <input className="text-input" placeholder={t('sandbox.queue.reviewNotePlaceholder')} maxLength={1000}
          value={note} onChange={e => setNote(e.target.value)} />
      </div>
    </details>}
    {notice && <div className="sandbox-message warn" role="alert">{notice}</div>}
    {error && <div className="sandbox-message failure" role="alert">{error}</div>}
    {items.map(item => <article key={item.id}>
      <div className="sandbox-row">
        <strong>{item.fileName}</strong>
        <span>{translateSandboxCategory(item.category, locale)}</span>
        <SubmissionStatusPill status={item.status} />
        <span className={'verdict-pill ' + item.validation.verdict}>{item.validation.verdict.toUpperCase()}</span>
      </div>
      <WikiLink title={item.wikiTitle} url={item.wikiUrl} />
      <div className="gallery-parts-chips" data-testid="submission-badges">
        <span>{item.submissionType === 'update' ? t('sandbox.queue.typeUpdate') : t('sandbox.queue.typeNew')}</span>
        <span>{item.sourceChannel === 'gpt_plugin' ? t('sandbox.queue.channelGpt')
          : item.sourceChannel === 'api_token' ? t('sandbox.queue.channelApiToken') : t('sandbox.queue.channelWeb')}</span>
        {item.wikiPageMissing && <span className="warn">{t('sandbox.queue.pageMissing')}</span>}
      </div>
      <div>{item.author || t('sandbox.queue.anonymous')}{item.verifiedAuthor && t('sandbox.queue.verifiedSuffix')} / {new Date(item.createdAt).toLocaleString(locale === 'en' ? 'en-US' : 'ko-KR')} / {item.validation.metrics.triangles.toLocaleString()} tris / {fmtBytes(item.fileSizeBytes)}</div>
      {item.reviewNote && <div>{t('sandbox.queue.reviewNote', { note: item.reviewNote })}</div>}
      {admin && item.status === 'pending' && <div className="sandbox-row">
        <button className="top-btn primary" disabled={!token || busy} onClick={() => review(item, 'approve')}>{t('sandbox.queue.approve')}</button>
        <button className="top-btn" disabled={!token || busy} onClick={() => review(item, 'reject')}>{t('sandbox.queue.reject')}</button>
      </div>}
      {admin && conflict?.id === item.id && <div className="sandbox-message warn" role="alert">
        <span>{conflict.message}</span>
        {conflict.candidates.map(id => <button className="top-btn" key={id} disabled={!token || busy}
          onClick={() => review(item, 'approve', id)}>{t('sandbox.queue.publishTo', { id })}</button>)}
      </div>}
    </article>)}
    {total > limit && <div className="sandbox-row">
      <button className="top-btn" disabled={!offset} onClick={() => setOffset(offset - limit)}>{t('common.previous')}</button>
      <button className="top-btn" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>{t('common.next')}</button>
    </div>}
  </div>;
}
