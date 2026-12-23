import { uploadCapabilities } from './uploadCapabilities';
import type { ReactNode } from 'react';
import type { StudioAuthStatus } from '../../api/studioApi';
import { isSafeHttpUrl } from '../../utils/studioConfig';
import { useI18n } from '../../i18n';

const DEFAULT_LOGIN_URL = 'https://sffwiki.org/index.php?title=Special:UserLogin';
const DEFAULT_SIGNUP_URL = 'https://sffwiki.org/index.php?title=Special:CreateAccount';

export function AuthBanner({ auth, loading, error, onRefresh }: {
  auth: StudioAuthStatus | null;
  loading: boolean;
  error: string;
  onRefresh: () => void;
}) {
  const { t } = useI18n();
  const { canPublish, pendingUploader, anonymousUploader } = uploadCapabilities(auth);
  const loginUrl = auth?.loginUrl && isSafeHttpUrl(auth.loginUrl) ? auth.loginUrl : DEFAULT_LOGIN_URL;
  const signupUrl = auth?.signupUrl && isSafeHttpUrl(auth.signupUrl) ? auth.signupUrl : DEFAULT_SIGNUP_URL;
  const refresh = <button type="button" className="top-btn" disabled={loading} onClick={onRefresh}>
    {loading ? t('sandbox.verifying') : t('sandbox.auth.recheck')}
  </button>;
  const links = <>
    <a className="top-btn" href={loginUrl} target="_blank" rel="noopener noreferrer">{t('sandbox.auth.login')}</a>
    <a className="top-btn" href={signupUrl} target="_blank" rel="noopener noreferrer">{t('sandbox.auth.signup')}</a>
  </>;
  let tone = 'failure';
  let body: ReactNode;
  if (!auth) {
    body = loading ? t('sandbox.auth.checking') : error || t('sandbox.auth.checkFailed');
  } else if (auth.authenticated && canPublish) {
    tone = 'success';
    body = <>{t('sandbox.auth.verifiedPre')}<strong>{auth.username}</strong>{t('sandbox.auth.verifiedPost')}</>;
  } else if (pendingUploader) {
    tone = 'warn';
    body = <>{t('sandbox.auth.pendingPre')}<code>pending</code>{t('sandbox.auth.pendingMid')}<strong>{auth.username}</strong>{t('sandbox.auth.pendingPost')}<strong>upza</strong>{t('sandbox.auth.pendingTail')}</>;
  } else if (anonymousUploader) {
    tone = 'warn';
    body = <>
      {t('sandbox.auth.anonPre')}<strong>{t('sandbox.auth.anonStrong')}</strong>
      {t('sandbox.auth.anonPost', { hour: auth.anonHourlyLimit ?? 10, day: auth.anonDailyLimit ?? 20 })}
    </>;
  } else if (auth.canUpload) {
    return null;
  } else if (auth.authUnavailable) {
    body = t('sandbox.auth.unavailable');
  } else if (!auth.authenticated) {
    body = <>{t('sandbox.auth.loginNeededPre')}<strong>{t('sandbox.auth.loginNeededStrong')}</strong>{t('sandbox.auth.loginNeededPost')}</>;
  } else if (auth.blocked) {
    body = <><strong>{auth.username}</strong>{t('sandbox.auth.blockedPost')}</>;
  } else {
    body = t('sandbox.auth.cannotUpload');
  }
  const showLinks = !auth?.authenticated;
  return <div className={`sandbox-message ${tone}`} role={tone === 'failure' ? 'alert' : 'status'}
    data-testid="studio-auth-banner">
    <span>{body}</span>
    <div className="sandbox-row">{showLinks && links}{refresh}</div>
  </div>;
}
