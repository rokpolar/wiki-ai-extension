import { LogIn, RefreshCw, ShieldCheck, UserPlus } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import type { StudioAuthStatus } from '../../api/studioApi';
import { useI18n } from '../../i18n';
import { isSafeHttpUrl } from '../../utils/studioConfig';
import { uploadCapabilities } from './uploadCapabilities';

const DEFAULT_LOGIN_URL = 'https://sffwiki.org/index.php?title=Special:UserLogin';
const DEFAULT_SIGNUP_URL = 'https://sffwiki.org/index.php?title=Special:CreateAccount';

type Tone = 'neutral' | 'success' | 'warn' | 'failure';

interface AccountView {
  tone: Tone;
  title?: ReactNode;
  detail?: ReactNode;
  /** Problems interrupt screen readers; ordinary account states do not. */
  alert?: boolean;
}

/** Account and connection strip under the modal title, shared by every tab. */
export function AuthBanner({ connected, auth, loading, refreshing, error, onRefresh, onReconnect }: {
  connected: boolean;
  auth: StudioAuthStatus | null;
  loading: boolean;
  refreshing: boolean;
  error: string;
  onRefresh: () => void;
  onReconnect: () => void | Promise<void>;
}) {
  const { t } = useI18n();
  const [reconnecting, setReconnecting] = useState(false);
  const { canPublish, pendingUploader, anonymousUploader } = uploadCapabilities(auth);
  const member = connected && !!auth?.authenticated && canPublish;

  function describe(): AccountView {
    if (!connected) return { tone: 'neutral', title: t('sandbox.auth.offlineTitle'), detail: t('sandbox.auth.offlineDetail') };
    if (!auth) {
      return error && !loading ? { tone: 'failure', detail: error, alert: true }
        : { tone: 'neutral', detail: t('sandbox.auth.checking') };
    }
    if (member) {
      return {
        tone: 'success',
        title: <>{t('sandbox.auth.verifiedPre')}<strong>{auth.username}</strong>)</>,
        detail: t('sandbox.auth.verifiedDetail'),
      };
    }
    if (pendingUploader) {
      return {
        tone: 'warn',
        title: <>{t('sandbox.auth.pendingPre')}<code>pending</code>{t('sandbox.auth.pendingMid')}<strong>{auth.username}</strong>)</>,
        detail: t('sandbox.auth.pendingDetail'),
      };
    }
    if (anonymousUploader) {
      return {
        tone: 'warn',
        title: t('sandbox.auth.guest'),
        detail: <>{t('sandbox.auth.anonPre')}<strong>{t('sandbox.auth.anonStrong')}</strong>
          {t('sandbox.auth.anonPost', { hour: auth.anonHourlyLimit ?? 10, day: auth.anonDailyLimit ?? 20 })}</>,
      };
    }
    if (auth.canUpload) return { tone: 'neutral', title: t('sandbox.auth.openTitle') };
    if (auth.authUnavailable) return { tone: 'failure', detail: t('sandbox.auth.unavailable'), alert: true };
    if (!auth.authenticated) {
      return {
        tone: 'failure',
        title: t('sandbox.auth.guest'),
        detail: <>{t('sandbox.auth.loginNeededPre')}<strong>{t('sandbox.auth.loginNeededStrong')}</strong>{t('sandbox.auth.loginNeededPost')}</>,
      };
    }
    return auth.blocked
      ? { tone: 'failure', detail: <><strong>{auth.username}</strong>{t('sandbox.auth.blockedPost')}</>, alert: true }
      : { tone: 'failure', title: auth.username, detail: t('sandbox.auth.cannotUpload'), alert: true };
  }

  async function reconnect() {
    setReconnecting(true);
    try {
      await onReconnect();
    } finally {
      setReconnecting(false);
    }
  }

  const { tone, title, detail, alert } = describe();
  const busy = connected ? refreshing : reconnecting;
  const checking = connected && !auth && loading;
  const refreshLabel = connected ? t('sandbox.auth.recheck') : t('sandbox.auth.reconnect');
  const icon = <RefreshCw size={13} className={busy ? 'sandbox-spin' : undefined} />;
  const loginUrl = isSafeHttpUrl(auth?.loginUrl) ? auth?.loginUrl : DEFAULT_LOGIN_URL;
  const signupUrl = isSafeHttpUrl(auth?.signupUrl) ? auth?.signupUrl : DEFAULT_SIGNUP_URL;

  return <div className={`sandbox-account ${tone}`} role={alert ? 'alert' : 'status'} aria-busy={busy}
    aria-label={t('sandbox.auth.regionAria')} data-testid="studio-auth-banner">
    <span className="sandbox-account-dot" aria-hidden="true" />
    <div className="sandbox-account-text">
      {title && <span className="sandbox-account-title">
        <span>{title}</span>
        {member && <span className={`sandbox-role ${auth?.isAdmin ? 'admin' : ''}`}>
          {auth?.isAdmin && <ShieldCheck size={11} />}
          {t(auth?.isAdmin ? 'sandbox.auth.roleAdmin' : 'sandbox.auth.roleMember')}
        </span>}
      </span>}
      {detail && <span className="sandbox-account-detail">{detail}</span>}
    </div>
    <div className="sandbox-account-actions">
      {connected && !checking && !auth?.authenticated && <>
        <a className="top-btn sm primary" href={loginUrl} target="_blank" rel="noopener noreferrer">
          <LogIn size={13} />{t('sandbox.auth.login')}</a>
        <a className="top-btn sm" href={signupUrl} target="_blank" rel="noopener noreferrer">
          <UserPlus size={13} />{t('sandbox.auth.signup')}</a>
      </>}
      {member
        ? <button type="button" className="icon-close-btn ghost" disabled={loading} title={refreshLabel}
          aria-label={refreshLabel} onClick={onRefresh}>{icon}</button>
        : <button type="button" className="top-btn sm" disabled={connected ? loading : reconnecting}
          onClick={connected ? onRefresh : () => void reconnect()}>{icon}{refreshLabel}</button>}
    </div>
  </div>;
}
