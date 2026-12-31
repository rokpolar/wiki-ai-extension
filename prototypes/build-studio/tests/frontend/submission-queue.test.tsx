// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  REQUEST_TIMEOUT_CODE, REVIEW_TIMEOUT_MS, fetchSpecRules, reviewModelSubmission, type ModelSubmission, type StudioAuthStatus,
} from '../../src/api/studioApi';
import { SubmissionQueue } from '../../src/components/sandbox/SubmissionQueue';

const request = vi.fn();
const refresh = vi.fn();
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

const item = (id: string, status = 'pending') => ({
  id, status, category: 'cooler', wikiTitle: id, wikiUrl: 'https://sffwiki.org/x', fileName: `${id}.glb`,
  fileSizeBytes: 900, createdAt: '2026-01-01T00:00:00Z', author: 'A', reviewNote: '',
  validation: { verdict: 'pass', metrics: { triangles: 1 } },
}) as unknown as ModelSubmission;
const page = (...items: ModelSubmission[]) => response({ items, total: items.length, limit: 20, offset: 0 });
const response = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: 'status', json: async () => data });

beforeEach(async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', request);
  window.history.replaceState(null, '', '/?admin=1');
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
  request.mockResolvedValue(page());
  await act(async () => root.render(<SubmissionQueue connected refresh={refresh} />));
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  window.history.replaceState(null, '', '/');
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.resetAllMocks();
});

const click = (text: string) => act(async () => {
  const button = [...host.querySelectorAll('button')].find((b) => b.textContent === text);
  if (!button) throw new Error(`no button ${text}: ${host.textContent}`);
  button.click();
});
const type = (value: string) => act(async () => {
  const field = host.querySelector<HTMLInputElement>('input[type="password"]')!;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, value);
  field.dispatchEvent(new Event('input', { bubbles: true }));
});
const show = (status: string) => act(async () => {
  const select = host.querySelector('select')!;
  select.value = status;
  select.dispatchEvent(new Event('change', { bubbles: true }));
});
const headers = (call: number) => (request.mock.calls[call][1] as RequestInit).headers as Record<string, string>;
const body = (call: number) => JSON.parse(String((request.mock.calls[call][1] as RequestInit).body));

async function openPending() {
  await show('pending');
  await type('first');
  request.mockResolvedValueOnce(page(item('secret')));
  await click('토큰 적용');
  expect(host.textContent).toContain('secret.glb');
}

it('sends nothing while the token is typed and one request when it is applied', async () => {
  await show('pending');
  expect(request).toHaveBeenCalledOnce();
  for (const value of ['f', 'fi', 'first']) await type(value);
  expect(request).toHaveBeenCalledOnce();
  await click('토큰 적용');
  expect(request).toHaveBeenCalledTimes(2);
  expect(headers(1)['X-Studio-Admin-Token']).toBe('first');
});

it('removes the private list as soon as the token changes and drops the older answer', async () => {
  await openPending();
  await type('firstX');
  expect(host.textContent).not.toContain('secret.glb');
  expect(request).toHaveBeenCalledTimes(2);

  let answerSlow = (_value: unknown) => {};
  request.mockReturnValueOnce(new Promise((resolve) => { answerSlow = resolve; }));
  await click('토큰 적용');
  const slow = (request.mock.lastCall![1] as RequestInit).signal!;
  await type('second');
  expect(slow.aborted).toBe(true);
  request.mockResolvedValueOnce(page(item('current')));
  await click('토큰 적용');
  await act(async () => answerSlow(page(item('stale'))));
  expect(host.textContent).toContain('current.glb');
  expect(host.textContent).not.toContain('stale.glb');
});

it('does not send the token with the public list or reload that list for it', async () => {
  request.mockResolvedValueOnce(page(item('public', 'approved')));
  await click('새로고침');
  const before = request.mock.calls.length;
  await type('first');
  await click('토큰 적용');
  expect(request).toHaveBeenCalledTimes(before);
  expect(headers(before - 1)).not.toHaveProperty('X-Studio-Admin-Token');
  expect(host.textContent).toContain('public.glb');
});

it('lets the reviewer pick the model after an ambiguous approval', async () => {
  await openPending();
  request.mockResolvedValueOnce(response({ detail: {
    code: 'model_target_conflict', message: '대상 모델이 확실하지 않습니다.', candidates: ['model-a', 'model-b'],
  } }, 409));
  await click('승인');
  expect(host.querySelector('article [role="alert"]')!.textContent).toContain('대상 모델이 확실하지 않습니다.');
  expect(refresh).not.toHaveBeenCalled();
  await click('model-b에 게시');
  expect(body(2)).toEqual({ reviewNote: '' });
  expect(body(3)).toEqual({ reviewNote: '', targetPartId: 'model-b' });
  expect(refresh).toHaveBeenCalledOnce();
  expect(host.querySelector('article [role="alert"]')).toBeNull();
});

it.each([
  ['a network failure', () => request.mockRejectedValueOnce(new TypeError('network'))],
  ['a proxy timeout', () => request.mockResolvedValueOnce(response({}, 504))],
])('says the result is unknown and reloads the list after %s', async (_name, fail) => {
  await openPending();
  fail();
  request.mockResolvedValueOnce(page(item('secret')));
  await click('승인');
  expect(host.querySelector('.sandbox-message.warn')!.textContent).toContain('secret.glb');
  expect(request).toHaveBeenCalledTimes(4);
  expect(refresh).toHaveBeenCalledOnce();
});

it('reloads after a review somebody else finished and reports a plain failure as one', async () => {
  await openPending();
  request.mockResolvedValueOnce(response({ detail: 'submission already reviewed' }, 409));
  await click('반려');
  expect(host.querySelector('.sandbox-message.warn')!.textContent).toContain('submission already reviewed');
  request.mockResolvedValueOnce(page(item('secret')));
  await click('새로고침');
  request.mockResolvedValueOnce(response({ detail: 'model storage unavailable' }, 503));
  await click('승인');
  expect(host.querySelector('.sandbox-message.failure')!.textContent).toContain('model storage unavailable');
  expect(refresh).not.toHaveBeenCalled();
});

it('waits 130 s for a review but 6 s for light reads', async () => {
  vi.useFakeTimers();
  request.mockImplementation((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
    init.signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
  }));
  const settled = vi.fn();
  const review = reviewModelSubmission('x', 'approve', 'token').catch((err) => { settled(); return err; });
  const read = fetchSpecRules().catch((err) => err);
  await vi.advanceTimersByTimeAsync(6_000);
  expect(await read).toMatchObject({ code: REQUEST_TIMEOUT_CODE });
  await vi.advanceTimersByTimeAsync(REVIEW_TIMEOUT_MS - 6_001);
  expect(settled).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1);
  expect(await review).toMatchObject({ code: REQUEST_TIMEOUT_CODE });
  expect(REVIEW_TIMEOUT_MS).toBe(130_000);

  const caller = new AbortController();
  const cancelled = fetchSpecRules(caller.signal).catch((err) => err);
  caller.abort();
  expect((await cancelled).name).toBe('AbortError');
});

describe('with a wiki administrator session', () => {
  const session = (isAdmin: boolean) => ({ authenticated: true, username: 'Boss', isAdmin }) as StudioAuthStatus;
  const recheck = vi.fn();
  const mount = (auth: StudioAuthStatus | null) => act(async () => root.render(
    <SubmissionQueue connected refresh={refresh} auth={auth} onRefreshAuth={recheck} />));
  const url = (call: number) => String(request.mock.calls[call][0]);
  const options = () => [...host.querySelectorAll('option')].map(o => o.value);

  beforeEach(async () => {
    await act(async () => root.unmount());
    window.history.replaceState(null, '', '/');
    root = createRoot(host);
    request.mockReset();
    request.mockResolvedValue(page());
  });

  it('opens on the pending queue and reviews without ?admin=1 or a token', async () => {
    request.mockResolvedValueOnce(page(item('0ADly8-abc'), item('other')));
    await mount(session(true));
    expect(url(0)).toContain('status=pending');
    expect(options()).toEqual(['pending', 'approved', 'rejected', '']);
    expect(host.querySelector('input[type="password"]')).toBeNull();
    expect(host.querySelector('article .submission-id code')!.textContent).toBe('0ADly8-abc');

    const note = host.querySelector<HTMLInputElement>('article input')!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(note, '좋아요');
      note.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(host.querySelectorAll<HTMLInputElement>('article input')[1].value).toBe('');
    await click('승인');
    expect(url(1)).toContain('/submissions/0ADly8-abc/approve');
    const init = request.mock.calls[1][1] as RequestInit;
    expect(init.credentials).toBe('include');
    expect(headers(1)).not.toHaveProperty('X-Studio-Admin-Token');
    expect(body(1)).toEqual({ reviewNote: '좋아요' });
    expect(refresh).toHaveBeenCalledOnce();
    expect(host.textContent).toContain('검수 대기 중인 모델이 없습니다');
  });

  it('keeps members on the public list and upgrades once the account turns out to be an administrator', async () => {
    request.mockResolvedValueOnce(page(item('public', 'approved'), item('odd')));
    await mount(session(false));
    expect(url(0)).toContain('status=approved');
    expect(options()).toEqual(['approved']);
    expect(host.querySelector('article input, .approve')).toBeNull();
    await mount(session(true));
    expect(url(1)).toContain('status=pending');
    request.mockResolvedValueOnce(page(item('public', 'approved')));
    await mount(null);
    expect(url(2)).toContain('status=approved');
  });

  it('rechecks the login when the server refuses the session', async () => {
    request.mockResolvedValueOnce(response({ detail: 'invalid admin token' }, 403));
    await mount(session(true));
    expect(recheck).toHaveBeenCalledOnce();
    expect(host.querySelector('.sandbox-message.failure')).not.toBeNull();
  });
});
