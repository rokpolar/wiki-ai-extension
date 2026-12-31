import { useEffect, useRef, useState } from 'react';
import { fetchStudioMe, type StudioAuthStatus } from '../../api/studioApi';
import { useI18n } from '../../i18n';

/** Returning to the tab fires both `focus` and `visibilitychange`; one check is enough. */
export const AUTH_RECHECK_COOLDOWN_MS = 1500;

export function useSandboxAuth(open: boolean, apiConnected: boolean) {
  const { t } = useI18n();
  const [auth, setAuth] = useState<StudioAuthStatus | null>(null);
  /** A check the user is waiting for (first load or manual). */
  const [authLoading, setAuthLoading] = useState(false);
  /** Any check in flight, including the silent ones when the window regains focus. */
  const [authRefreshing, setAuthRefreshing] = useState(false);
  const [failed, setFailed] = useState(false);
  const latestAuth = useRef<StudioAuthStatus | null>(null);
  const activeCheck = useRef<AbortController | null>(null);
  const lastSuccess = useRef(-Infinity);

  async function check(background: boolean) {
    if (background && (activeCheck.current || Date.now() - lastSuccess.current < AUTH_RECHECK_COOLDOWN_MS)) return;
    activeCheck.current?.abort();
    const controller = new AbortController();
    activeCheck.current = controller;
    setAuthRefreshing(true);
    if (!background) setAuthLoading(true);
    const apply = (next: StudioAuthStatus | null) => {
      latestAuth.current = next;
      setAuth(next);
      setFailed(!next);
    };
    try {
      const status = await fetchStudioMe(controller.signal);
      if (controller.signal.aborted) return;
      if (!status.authUnavailable) lastSuccess.current = Date.now();
      // An outage during a silent recheck says nothing new about the account; the server checks it anyway.
      if (!(background && status.authUnavailable && latestAuth.current)) apply(status);
    } catch {
      if (controller.signal.aborted) return;
      if (!(background && latestAuth.current)) apply(null);
    } finally {
      if (activeCheck.current === controller) {
        activeCheck.current = null;
        setAuthRefreshing(false);
        setAuthLoading(false);
      }
    }
  }

  const refreshAuth = () => check(false);

  useEffect(() => {
    if (!open || !apiConnected) return;
    void check(false);
    const recheck = () => { if (document.visibilityState === 'visible') void check(true); };
    window.addEventListener('focus', recheck);
    document.addEventListener('visibilitychange', recheck);
    return () => {
      window.removeEventListener('focus', recheck);
      document.removeEventListener('visibilitychange', recheck);
      activeCheck.current?.abort();
      activeCheck.current = null;
    };
    // `check` only touches refs and state setters, so the first closure stays valid.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, apiConnected]);

  function uploadHint() {
    if (!apiConnected || auth?.canUpload) return '';
    if (!auth) return t(authLoading ? 'sandbox.hook.authChecking' : 'sandbox.hook.authNeedCheck');
    if (auth.authUnavailable) return t('sandbox.hook.authUnavailable');
    if (auth.authenticated && auth.blocked) return t('sandbox.hook.authBlocked');
    if (auth.authenticated && auth.pending) return t('sandbox.hook.authPending');
    return t('sandbox.hook.authLoginNeeded');
  }

  return {
    auth, authLoading, authRefreshing, authError: failed ? t('sandbox.auth.checkFailed') : '',
    refreshAuth, authHint: uploadHint(),
  };
}
