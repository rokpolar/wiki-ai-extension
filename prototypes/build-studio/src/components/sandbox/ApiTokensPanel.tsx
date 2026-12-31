import { useEffect, useState, type FormEvent } from 'react';
import { Copy, KeyRound } from 'lucide-react';
import {
  API_TOKEN_SCOPES, StudioApiError, createApiToken, listApiTokens, revokeApiToken,
  type ApiTokenCreateResponse, type ApiTokenScope, type ApiTokenSummary, type StudioAuthStatus,
} from '../../api/studioApi';
import { assetUrl } from '../../engine/core/assetUrl';
import { useI18n, type TranslationKey } from '../../i18n';
import { SandboxCard } from './SandboxCard';

const SCOPE_LABELS: Record<ApiTokenScope, TranslationKey> = {
  'models:read': 'sandbox.tokens.scope.read',
  'models:validate': 'sandbox.tokens.scope.validate',
  'models:convert': 'sandbox.tokens.scope.convert',
  'models:submit': 'sandbox.tokens.scope.submit',
};
const TTL_DAYS = [30, 90, 180, 365];
const DEFAULT_TTL_DAYS = 90;
const MAX_NAME_LENGTH = 60;

export interface ApiTokensPanelProps {
  connected: boolean;
  auth: StudioAuthStatus | null;
  authLoading: boolean;
  onRefreshAuth: () => void;
}

export function ApiTokensPanel({ connected, auth, authLoading, onRefreshAuth }: ApiTokensPanelProps) {
  const { t } = useI18n();
  if (!connected) return <div className="gallery-empty">{t('sandbox.queue.apiRequired')}</div>;
  if (!auth?.authenticated || auth.blocked) {
    // The account strip above the tabs already offers login and recheck.
    const reason = !auth && authLoading ? 'sandbox.auth.checking' : !auth || auth.authUnavailable ? 'sandbox.tokens.authUnknown'
      : auth.blocked ? 'sandbox.tokens.blocked' : 'sandbox.tokens.loginRequired';
    return <div className="sandbox-col sandbox-panel">
      <div className="sandbox-empty" role="status">
        <KeyRound size={24} />
        <strong>{t('sandbox.tokens.title')}</strong>
        {t(reason)}
      </div>
    </div>;
  }
  // Keyed by account so a re-login never shows the previous user's tokens.
  return <TokenManager key={auth.userId ?? auth.username} onRefreshAuth={onRefreshAuth} />;
}

function TokenManager({ onRefreshAuth }: { onRefreshAuth: () => void }) {
  const { locale, t } = useI18n();
  const [tokens, setTokens] = useState<ApiTokenSummary[] | null>(null);
  const [name, setName] = useState('');
  const [scopes, setScopes] = useState<ApiTokenScope[]>([...API_TOKEN_SCOPES]);
  const [ttlDays, setTtlDays] = useState(DEFAULT_TTL_DAYS);
  const [created, setCreated] = useState<ApiTokenCreateResponse | null>(null);
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const showError = (err: unknown) => {
    if (err instanceof StudioApiError && err.isAuthError) onRefreshAuth();
    setError(err instanceof StudioApiError && err.code === 'token_limit_exceeded'
      ? t('sandbox.tokens.limitExceeded')
      : t('sandbox.tokens.requestFailed', { message: err instanceof Error ? err.message : String(err) }));
  };

  useEffect(() => {
    const controller = new AbortController();
    listApiTokens(controller.signal)
      .then(result => { if (!controller.signal.aborted) setTokens(result.tokens); })
      .catch(err => { if (!controller.signal.aborted) showError(err); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const clearSecret = () => {
    setCreated(null);
    setCopyState('idle');
  };

  async function mutateToken(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      showError(err);
    } finally {
      setBusy(false);
    }
  }

  function create(event: FormEvent) {
    event.preventDefault();
    if (busy || !name.trim() || !scopes.length) return;
    clearSecret();
    return mutateToken(async () => {
      const result = await createApiToken({ name: name.trim(), scopes, expiresInDays: ttlDays });
      setCreated(result);
      setTokens(prev => [result.record, ...(prev ?? [])]);
      setName('');
    });
  }

  function revoke(id: string) {
    return mutateToken(async () => {
      await revokeApiToken(id);
      setTokens(prev => prev?.map(item => item.id === id ? { ...item, revokedAt: new Date().toISOString() } : item) ?? null);
      if (created?.record.id === id) clearSecret();
    });
  }

  async function copySecret() {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.token);
      setCopyState('copied');
    } catch {
      setCopyState('failed');
    }
  }

  const formatDate = (iso: string) => new Date(iso).toLocaleDateString(locale === 'en' ? 'en-US' : 'ko-KR');
  // The example uses a variable: a pasted token would end up in the shell history.
  const usage = `Authorization: Bearer $SFFWIKI_TOKEN\n\ncurl -H "Authorization: Bearer $SFFWIKI_TOKEN" \\\n  ${
    new URL(assetUrl('/api/studio/me'), window.location.origin).href}`;

  return <div className="sandbox-col sandbox-panel">
    <SandboxCard title={t('sandbox.tokens.title')} icon={<KeyRound size={14} />}>
    <div className="sandbox-submeta">{t('sandbox.tokens.desc')}</div>

    <form className="api-token-form" onSubmit={create}>
      <div className="sandbox-row">
        <label className="field-group">
          <span>{t('sandbox.tokens.name')}</span>
          <input className="text-input" required maxLength={MAX_NAME_LENGTH} autoComplete="off" value={name}
            placeholder={t('sandbox.tokens.namePlaceholder')} onChange={e => setName(e.target.value)} />
        </label>
        <label className="field-group">
          <span>{t('sandbox.tokens.ttl')}</span>
          <select value={ttlDays} onChange={e => setTtlDays(Number(e.target.value))}>
            {TTL_DAYS.map(days => <option key={days} value={days}>{t('sandbox.tokens.ttlDays', { days })}</option>)}
          </select>
        </label>
      </div>
      <fieldset className="api-token-scopes">
        <legend>{t('sandbox.tokens.scopes')}</legend>
        {API_TOKEN_SCOPES.map(scope => <label key={scope}>
          <input type="checkbox" value={scope} checked={scopes.includes(scope)} onChange={e => setScopes(
            // Rebuilt from the constant list so the order stays stable.
            API_TOKEN_SCOPES.filter(item => item === scope ? e.target.checked : scopes.includes(item)),
          )} />
          <span><code>{scope}</code> {t(SCOPE_LABELS[scope])}</span>
        </label>)}
      </fieldset>
      <button type="submit" className="top-btn primary" disabled={busy || !name.trim() || !scopes.length}>
        {busy ? t('sandbox.tokens.creating') : t('sandbox.tokens.create')}
      </button>
    </form>
    </SandboxCard>

    {error && <div className="sandbox-message failure" role="alert">{error}</div>}

    {created && <div className="sandbox-message success api-token-secret" role="status" data-testid="new-api-token">
      <strong>{t('sandbox.tokens.createdTitle', { name: created.record.name })}</strong>
      <div className="api-token-warning">{t('sandbox.tokens.onceWarning')}</div>
      <div className="sandbox-row">
        <input className="text-input" readOnly value={created.token} aria-label={t('sandbox.tokens.secretAria')}
          onFocus={e => e.target.select()} />
        <button type="button" className={`top-btn ${copyState === 'copied' ? 'copied' : ''}`} onClick={copySecret}>
          <Copy size={13} /> {copyState === 'copied' ? t('common.copied') : t('sandbox.tokens.copy')}
        </button>
      </div>
      {copyState === 'failed' && <div role="alert">{t('common.clipboardFailed')}</div>}
      <span>{t('sandbox.tokens.usage')}</span>
      <pre>{usage}</pre>
      <button type="button" className="top-btn" onClick={clearSecret}>{t('sandbox.tokens.dismiss')}</button>
    </div>}

    <SandboxCard title={t('sandbox.tokens.listTitle')}>
    {!tokens ? !error && <div role="status">{t('common.loading')}</div>
      : !tokens.length && <div>{t('sandbox.tokens.empty')}</div>}
    {tokens?.map(item => {
      const expired = !!item.expiresAt && Date.parse(item.expiresAt) <= Date.now();
      return <article key={item.id} data-token-id={item.id}>
        <div className="sandbox-row">
          <strong>{item.name}</strong>
          <code>{item.prefix}…</code>
          {item.revokedAt ? <span className="verdict-pill fail">{t('sandbox.tokens.revoked')}</span>
            : expired ? <span className="verdict-pill warn">{t('sandbox.tokens.expired')}</span>
              : <button type="button" className="top-btn danger" disabled={busy}
                aria-label={t('sandbox.tokens.revokeAria', { name: item.name })}
                onClick={() => revoke(item.id)}>{t('sandbox.tokens.revoke')}</button>}
        </div>
        <div className="gallery-parts-chips">{item.scopes.map(scope => <span key={scope}>{scope}</span>)}</div>
        <div className="sandbox-submeta">
          {t('sandbox.tokens.created', { date: formatDate(item.createdAt) })} / {item.expiresAt
            ? t('sandbox.tokens.expires', { date: formatDate(item.expiresAt) }) : t('sandbox.tokens.noExpiry')} / {item.lastUsedAt
            ? t('sandbox.tokens.lastUsed', { date: formatDate(item.lastUsedAt) }) : t('sandbox.tokens.neverUsed')}
        </div>
      </article>;
    })}
    </SandboxCard>
  </div>;
}
