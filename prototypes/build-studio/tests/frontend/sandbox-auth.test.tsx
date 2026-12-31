// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fetchStudioMe, listModelSubmissions, reviewModelSubmission } from '../../src/api/studioApi';
import { AuthBanner } from '../../src/components/sandbox/AuthBanner';
import { AUTH_RECHECK_COOLDOWN_MS, useSandboxAuth } from '../../src/components/sandbox/useSandboxAuth';

const GUEST = {
  authenticated: false, username: null, userId: null, groups: [], canUpload: false, canPublishImmediately: false,
  isAdmin: false, pending: false, blocked: false, reason: 'login_required', authRequired: true,
  loginUrl: 'https://sffwiki.org/login', signupUrl: 'https://sffwiki.org/signup',
};
const MEMBER = { ...GUEST, authenticated: true, username: 'Assembler', userId: 42, canUpload: true,
  canPublishImmediately: true, reason: null };

const request = vi.fn();
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
let hook: ReturnType<typeof useSandboxAuth>;
let visibility: DocumentVisibilityState;

function Harness({ open = true, connected = true }: { open?: boolean; connected?: boolean }) {
  hook = useSandboxAuth(open, connected);
  return <AuthBanner connected={connected} auth={hook.auth} loading={hook.authLoading} refreshing={hook.authRefreshing}
    error={hook.authError} onRefresh={() => void hook.refreshAuth()} onReconnect={vi.fn()} />;
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', request);
  vi.useFakeTimers();
  visibility = 'visible';
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  request.mockReset();
});

const answer = (data: unknown) => ({ ok: true, status: 200, json: async () => data });
const reply = (data: unknown) => request.mockResolvedValueOnce(answer(data));
const render = (props = {}) => act(async () => root.render(<Harness {...props} />));
const focus = () => act(async () => { window.dispatchEvent(new Event('focus')); });
const later = () => act(async () => { vi.advanceTimersByTime(AUTH_RECHECK_COOLDOWN_MS); });
const banner = () => host.querySelector('[data-testid="studio-auth-banner"]')!;

it.each([
  ['fetchStudioMe', () => fetchStudioMe()],
  ['listModelSubmissions', () => listModelSubmissions({ status: 'pending' })],
  ['reviewModelSubmission', () => reviewModelSubmission('a', 'approve', '')],
])('%s always sends the session cookie and no empty admin token', async (_name, call) => {
  reply({});
  await call();
  const init = request.mock.lastCall![1] as RequestInit;
  expect(init.credentials).toBe('include');
  expect(init.headers).not.toHaveProperty('X-Studio-Admin-Token');
  expect(init.headers).toHaveProperty('X-Studio-Client', 'web');
});

it('never reads the login state from the HTTP cache', async () => {
  reply({});
  await fetchStudioMe();
  expect((request.mock.lastCall![1] as RequestInit).cache).toBe('no-store');
});

it('notices a login made in another tab when the window regains focus', async () => {
  reply(GUEST);
  await render();
  expect(banner().textContent).toContain('비로그인');
  await later();
  reply(MEMBER);
  await focus();
  expect(banner().textContent).toContain('Assembler');
  expect(banner().textContent).toContain('승인 회원');
});

it('rechecks on visibilitychange only when visible, once per return and not within the cooldown', async () => {
  reply(MEMBER);
  await render();
  const change = () => act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
  await focus();
  expect(request).toHaveBeenCalledTimes(1);
  await later();
  visibility = 'hidden';
  await change();
  expect(request).toHaveBeenCalledTimes(1);
  visibility = 'visible';
  let finish = (_value: unknown) => {};
  request.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  await change();
  await focus();
  expect(request).toHaveBeenCalledTimes(2);
  // The known account stays on screen while the check runs.
  expect(hook.authLoading).toBe(false);
  expect(hook.authRefreshing).toBe(true);
  expect(banner().textContent).toContain('Assembler');
  await act(async () => finish(answer({ ...MEMBER, isAdmin: true })));
  expect(hook.authRefreshing).toBe(false);
  expect(banner().textContent).toContain('관리자');
});

it('keeps the known account when a silent recheck fails, but reports a manual failure and recovers', async () => {
  reply(MEMBER);
  await render();
  for (const fail of [
    () => request.mockRejectedValueOnce(new TypeError('offline')),
    () => reply({ ...GUEST, authUnavailable: true }),
  ]) {
    await later();
    fail();
    await focus();
    expect(hook.auth?.username).toBe('Assembler');
    expect(hook.authError).toBe('');
  }
  request.mockRejectedValueOnce(new TypeError('offline'));
  await act(async () => hook.refreshAuth());
  expect(banner().getAttribute('role')).toBe('alert');
  expect(hook.authError).not.toBe('');
  reply(MEMBER);
  await act(async () => hook.refreshAuth());
  expect(hook.authError).toBe('');
  expect(banner().textContent).toContain('Assembler');
});

it('stops checking once the modal closes or the API disconnects', async () => {
  reply(MEMBER);
  await render();
  await later();
  await render({ open: false });
  await focus();
  await render({ connected: false });
  await focus();
  expect(request).toHaveBeenCalledTimes(1);
  expect(banner().textContent).toContain('오프라인');
});
