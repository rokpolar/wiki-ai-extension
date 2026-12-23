import { useEffect, useRef, useState } from 'react';
import { fetchStudioMe, type StudioAuthStatus } from '../../api/studioApi';
import { useI18n } from '../../i18n';

export function useSandboxAuth(open: boolean, apiConnected: boolean) {
  const { t } = useI18n();
  const [auth, setAuth] = useState<StudioAuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(false);
  const [authError, setAuthError] = useState('');
  const authRequest = useRef<AbortController | null>(null);

  async function refreshAuth() {
    authRequest.current?.abort();
    const controller = new AbortController();
    authRequest.current = controller;
    setAuthLoading(true);
    setAuthError('');
    try {
      const status = await fetchStudioMe(controller.signal);
      if (!controller.signal.aborted) setAuth(status);
    } catch {
      if (controller.signal.aborted) return;
      setAuth(null);
      setAuthError(t('sandbox.auth.checkFailed'));
    } finally {
      if (!controller.signal.aborted) setAuthLoading(false);
    }
  }

  useEffect(() => {
    if (!open || !apiConnected) return;
    void refreshAuth();
    return () => authRequest.current?.abort();
  }, [open, apiConnected]);

  function uploadHint() {
    if (!apiConnected || auth?.canUpload) return '';
    if (!auth) return t(authLoading ? 'sandbox.hook.authChecking' : 'sandbox.hook.authNeedCheck');
    if (auth.authUnavailable) return t('sandbox.hook.authUnavailable');
    if (auth.authenticated && auth.blocked) return t('sandbox.hook.authBlocked');
    if (auth.authenticated && auth.pending) return t('sandbox.hook.authPending');
    return t('sandbox.hook.authLoginNeeded');
  }

  return { auth, authLoading, authError, refreshAuth, authHint: uploadHint() };
}
