// @vitest-environment jsdom
import { act, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  createApiToken, discardDraftSubmission, getModelDetail, getSubmission, listApiTokens, listMySubmissions,
  publishDraftSubmission, revokeApiToken, submissionFileUrl, submitCommunityModel, validateGlbFile,
  type ModelSubmission, type StudioAuthStatus,
} from '../../src/api/studioApi';
import { ApiTokensPanel } from '../../src/components/sandbox/ApiTokensPanel';
import { SubmissionQueue } from '../../src/components/sandbox/SubmissionQueue';
import { DraftPreviewBanner, type DraftPreviewBannerProps } from '../../src/components/studio/DraftPreviewBanner';
import type { StudioEngine } from '../../src/engine/StudioEngine';
import { useSandboxPreview, type SandboxPreview } from '../../src/hooks/useSandboxPreview';
import { makeGlb } from './glb-fixture';
import { publishedCaseId, parsePreviewId, useDraftPreview, type DraftPreview, type DraftPreviewOptions } from '../../src/hooks/useDraftPreview';

const request = vi.fn();
const writeText = vi.fn();
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', request);
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  window.history.replaceState(null, '', '/');
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

function reply(data: unknown, status = 200) {
  request.mockResolvedValueOnce({
    ok: status < 400, status, statusText: 'status', json: async () => data, blob: async () => new Blob(['glTF']),
  });
}
const render = (node: ReactNode) => act(async () => root.render(node));
const findButton = (text: string) =>
  Array.from(host.querySelectorAll('button')).find(b => b.textContent?.trim() === text);
const click = (text: string) => act(async () => {
  const found = findButton(text);
  if (!found) throw new Error(`Button missing: ${text} in ${host.textContent}`);
  found.click();
});
async function type(value: string) {
  const field = host.querySelector<HTMLInputElement>('input[maxlength="60"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, value);
    field.dispatchEvent(new Event('input', { bubbles: true }));
  });
}
function lastCall() {
  const [url, init] = request.mock.lastCall as [string, RequestInit];
  return { url, init, headers: init.headers as Record<string, string> };
}

const DRAFT = {
  id: 'draft12345', status: 'draft', category: 'cooler', wikiTitle: 'NH-L9i', wikiUrl: 'https://sffwiki.org/x',
  fileName: 'cooler.glb', fileSizeBytes: 900, createdAt: '2026-01-01T00:00:00Z', author: 'Assembler',
  sourceChannel: 'api_token', validation: { verdict: 'pass', metrics: { triangles: 1 } },
} as unknown as ModelSubmission;

describe('submissionsApi: tokens, drafts, validation', () => {
  const glb = new File(['x'], 'a.glb');
  it.each<[string, () => Promise<unknown>, string, string]>([
    ['listApiTokens', () => listApiTokens(), 'GET', '/api/studio/tokens'],
    ['createApiToken', () => createApiToken({ name: 'n', scopes: ['models:read'], expiresInDays: 30 }),
      'POST', '/api/studio/tokens'],
    ['revokeApiToken', () => revokeApiToken('a/b'), 'DELETE', '/api/studio/tokens/a%2Fb'],
    ['listMySubmissions', () => listMySubmissions({ status: 'draft', limit: 5 }),
      'GET', '/api/studio/submissions/mine?status=draft&limit=5'],
    ['getSubmission', () => getSubmission('draft12345'), 'GET', '/api/studio/submissions/draft12345'],
    ['publishDraftSubmission', () => publishDraftSubmission('draft12345', 'hi'),
      'POST', '/api/studio/submissions/draft12345/publish'],
    ['discardDraftSubmission', () => discardDraftSubmission('draft12345'),
      'DELETE', '/api/studio/submissions/draft12345'],
    ['getModelDetail', () => getModelDetail('nh-l9i'), 'GET', '/api/studio/models/nh-l9i'],
    ['validateGlbFile', () => validateGlbFile(glb, 'cooler', 'NH-L9i'), 'POST', '/api/studio/validate'],
  ])('%s sends the session cookie and client header', async (_name, call, method, url) => {
    reply({ ok: true });
    await expect(call()).resolves.toEqual({ ok: true });
    const sent = lastCall();
    expect(sent.url).toBe(url);
    expect(sent.init.method ?? 'GET').toBe(method);
    expect(sent.init.credentials).toBe('include');
    expect(sent.headers['X-Studio-Client']).toBe('web');
  });

  it('sends the expected bodies', async () => {
    reply({});
    await createApiToken({ name: 'n', scopes: ['models:read'], expiresInDays: 30 });
    expect(JSON.parse(lastCall().init.body as string)).toEqual({ name: 'n', scopes: ['models:read'], expiresInDays: 30 });
    reply({});
    await publishDraftSubmission('draft12345', 'hi');
    expect(JSON.parse(lastCall().init.body as string)).toEqual({ note: 'hi' });
    reply({});
    await validateGlbFile(glb, 'cooler', 'NH-L9i');
    const form = lastCall().init.body as FormData;
    expect([form.get('category'), form.get('wikiTitle'), (form.get('file') as File).name]).toEqual(['cooler', 'NH-L9i', 'a.glb']);
    expect(lastCall().headers['Content-Type']).toBeUndefined();
  });

  it('only sends the draft flag when requested', async () => {
    for (const draft of [true, false]) {
      reply({});
      await submitCommunityModel({ file: glb, category: 'cooler', wikiTitle: 'x', draft });
      expect(lastCall().init.credentials).toBe('include');
      expect((lastCall().init.body as FormData).get('draft')).toBe(draft ? 'true' : null);
    }
  });

  it('builds the draft file URL', () => {
    expect(submissionFileUrl('draft12345')).toBe('/api/studio/submissions/draft12345/file');
  });
});

describe('ApiTokensPanel', () => {
  const AUTH: StudioAuthStatus = {
    authenticated: true, username: 'Assembler', userId: 42, groups: ['user'], canUpload: true, pending: false,
    blocked: false, reason: null, loginUrl: 'https://sffwiki.org/login', signupUrl: 'https://sffwiki.org/signup',
  };
  const record = {
    id: 'tok1', name: 'script', prefix: 'sff_pat_abcd', scopes: ['models:read'],
    createdAt: '2026-01-01T00:00:00Z', expiresAt: '2999-01-01T00:00:00Z',
  };
  const secret = 'sff_pat_abcd_secret';
  const panel = (auth: StudioAuthStatus | null = AUTH) => <ApiTokensPanel connected auth={auth}
    authLoading={false} authError="" onRefreshAuth={vi.fn()} />;

  it('shows guidance without calling the API when logged out or blocked', async () => {
    await render(panel({ ...AUTH, authenticated: false, username: null, canUpload: false }));
    expect(host.textContent).toContain('SFFWiki에 로그인해 주세요');
    expect(host.querySelector('form')).toBeNull();
    await render(panel({ ...AUTH, blocked: true, canUpload: false }));
    expect(host.textContent).toContain('차단된 계정은 API 토큰을 사용할 수 없습니다');
    expect(request).not.toHaveBeenCalled();
  });

  it('shows a new token once, copies it, and clears it on dismiss', async () => {
    reply({ tokens: [] });
    await render(panel());
    expect(host.textContent).toContain('아직 만든 토큰이 없습니다');
    await type('script');
    reply({ token: secret, record }, 201);
    await click('토큰 만들기');
    expect(JSON.parse(lastCall().init.body as string)).toEqual({
      name: 'script', scopes: ['models:read', 'models:validate', 'models:convert', 'models:submit'], expiresInDays: 90,
    });
    const box = host.querySelector('[data-testid="new-api-token"]')!;
    expect(box.querySelector('input')!.value).toBe(secret);
    expect(box.textContent).toContain('한 번만 표시');
    expect(box.querySelector('pre')!.textContent).toContain('Authorization: Bearer');
    writeText.mockResolvedValueOnce(undefined);
    await click('복사');
    expect(writeText).toHaveBeenCalledWith(secret);
    expect(findButton('복사됨')).toBeDefined();
    await click('저장했습니다 / 닫기');
    expect(host.innerHTML).not.toContain(secret);
    expect(host.querySelector('[data-token-id="tok1"]')).not.toBeNull();
  });

  it('clears the previous secret when creating another token, even if that fails with 409', async () => {
    reply({ tokens: [] });
    await render(panel());
    await type('one');
    reply({ token: secret, record }, 201);
    await click('토큰 만들기');
    await type('two');
    reply({ detail: { code: 'token_limit_exceeded', message: 'active token limit reached (10)' } }, 409);
    await click('토큰 만들기');
    expect(host.querySelector('[role="alert"]')!.textContent).toContain('활성 토큰 수가 한도에 도달했습니다');
    expect(host.innerHTML).not.toContain(secret);
  });

  it('lists tokens and only lets active ones be revoked', async () => {
    reply({ tokens: [record, { ...record, id: 'tok2', name: 'old', revokedAt: '2026-02-01T00:00:00Z' },
      { ...record, id: 'tok3', name: 'stale', expiresAt: '2020-01-01T00:00:00Z' }] });
    await render(panel());
    const row = (id: string) => host.querySelector(`[data-token-id="${id}"]`)!;
    expect(row('tok1').textContent).toContain('sff_pat_abcd');
    expect(row('tok1').textContent).toContain('models:read');
    expect(row('tok2').textContent).toContain('폐기됨');
    expect(row('tok3').textContent).toContain('만료됨');
    expect(host.querySelectorAll('article button')).toHaveLength(1);
    reply({ revoked: true, id: 'tok1' });
    await click('폐기');
    expect(lastCall().url).toBe('/api/studio/tokens/tok1');
    expect(row('tok1').textContent).toContain('폐기됨');
    expect(host.querySelectorAll('article button')).toHaveLength(0);
  });
});

describe('DraftPreviewBanner', () => {
  const handlers = { onPublish: vi.fn(), onDiscard: vi.fn(), onClose: vi.fn() };
  const banner = (props: Partial<DraftPreviewBannerProps> = {}) => <DraftPreviewBanner submission={DRAFT}
    loading={false} busy={false} error={null} {...handlers} {...props} />;

  it('offers publish, discard and close for a draft', async () => {
    await render(banner());
    for (const text of ['드래프트', 'NH-L9i', 'PASS']) expect(host.textContent).toContain(text);
    await click('게시 확정');
    await click('드래프트 폐기');
    await click('닫기');
    for (const handler of Object.values(handlers)) expect(handler).toHaveBeenCalledTimes(1);
  });

  it.each([['pending', '대기 중'], ['approved', '승인됨']] as const)('hides draft actions when %s', async (status, label) => {
    await render(banner({ submission: { ...DRAFT, status } }));
    expect(host.textContent).toContain(label);
    expect(findButton('게시 확정')).toBeUndefined();
    expect(findButton('드래프트 폐기')).toBeUndefined();
    expect(findButton('닫기')).toBeDefined();
  });

  it('shows loading, error and busy states', async () => {
    await render(banner({ submission: null, loading: true }));
    expect(host.querySelector('[role="status"]')!.textContent).toContain('불러오는 중');
    await render(banner({ submission: null, error: '문제 발생' }));
    expect(host.querySelector('[role="alert"]')!.textContent).toBe('문제 발생');
    expect(findButton('게시 확정')).toBeUndefined();
    await render(banner({ busy: true }));
    expect(Array.from(host.querySelectorAll('button')).every(b => b.disabled)).toBe(true);
  });
});

describe('useDraftPreview', () => {
  let draft: DraftPreview;
  const spies = { onPreviewModel: vi.fn(), onExitPreview: vi.fn(), onRefreshCatalog: vi.fn(), showToast: vi.fn() };
  function Harness(props: Pick<DraftPreviewOptions, 'engineReady'>) {
    draft = useDraftPreview({ ...spies, ...props });
    return null;
  }
  async function load() {
    window.history.replaceState(null, '', '/?case=lp-p8&preview=draft12345');
    reply(DRAFT);
    reply(null);
    await render(<Harness engineReady />);
  }

  it('accepts only well-formed ids', () => {
    expect(parsePreviewId('?preview=draft12345')).toBe('draft12345');
    for (const bad of ['', '?preview=short', '?preview=../../etc/passwd', `?preview=${'a'.repeat(25)}`]) {
      expect(parsePreviewId(bad)).toBeNull();
    }
  });

  it('waits for the engine, then loads the GLB once', async () => {
    window.history.replaceState(null, '', '/?preview=draft12345');
    await render(<Harness engineReady={false} />);
    expect(request).not.toHaveBeenCalled();
    expect(draft.loading).toBe(true);
    reply(DRAFT);
    reply(null);
    await render(<Harness engineReady />);
    expect(request.mock.calls[1]).toEqual(['/api/studio/submissions/draft12345/file',
      expect.objectContaining({ credentials: 'include' })]);
    const [file, category] = spies.onPreviewModel.mock.calls[0];
    expect([file.name, file.type, category]).toEqual(['cooler.glb', 'model/gltf-binary', 'cooler']);
    expect(draft.loading).toBe(false);
    // A later case switch toggles readiness but must not download the draft again.
    await render(<Harness engineReady={false} />);
    await render(<Harness engineReady />);
    expect(request).toHaveBeenCalledTimes(2);
  });

  it.each([['approved', '게시했습니다'], ['pending', '검수 대기열']])('publishes (%s) and leaves the preview', async (status, toast) => {
    await load();
    reply({ ...DRAFT, status });
    await act(async () => draft.publishDraft('note'));
    expect(window.location.search).toBe('?case=lp-p8');
    expect(draft.previewId).toBeNull();
    expect(spies.onExitPreview).toHaveBeenCalledTimes(1);
    expect(spies.onRefreshCatalog).toHaveBeenCalledTimes(1);
    expect(spies.showToast).toHaveBeenCalledWith(expect.stringContaining(toast));
  });

  it('discards the draft and leaves the preview', async () => {
    await load();
    reply({ deleted: true, id: DRAFT.id });
    await act(async () => draft.discardDraft());
    expect(lastCall().init.method).toBe('DELETE');
    expect(draft.previewId).toBeNull();
    expect(spies.showToast).toHaveBeenCalledWith('드래프트를 폐기했습니다.');
  });

  it('keeps the draft open when publishing fails', async () => {
    await load();
    reply({ detail: { code: 'wiki_unavailable', message: '위키 오류' } }, 503);
    await act(async () => draft.publishDraft());
    expect(draft.error).toContain('위키 오류');
    expect(draft.busy).toBe(false);
    expect(draft.draftSubmission?.id).toBe(DRAFT.id);
    expect(window.location.search).toContain('preview=draft12345');
    expect(spies.onExitPreview).not.toHaveBeenCalled();
  });

  it('explains that only the author can open a draft', async () => {
    window.history.replaceState(null, '', '/?preview=draft12345');
    reply({ detail: { code: 'not_owner', message: 'no' } }, 403);
    await render(<Harness engineReady />);
    expect(draft.error).toContain('작성자만 볼 수 있습니다');
    expect(spies.onPreviewModel).not.toHaveBeenCalled();
  });

  it('cancels a pending load on close', async () => {
    window.history.replaceState(null, '', '/?preview=draft12345');
    request.mockReturnValueOnce(new Promise(() => {}));
    await render(<Harness engineReady />);
    await act(async () => draft.closePreview());
    expect((request.mock.calls[0][1] as RequestInit).signal!.aborted).toBe(true);
    expect(window.location.search).toBe('');
    expect(draft.loading).toBe(false);
  });
});

describe('closing a draft while it is still loading', () => {
  let draft: DraftPreview;
  let sandbox: SandboxPreview;
  const engine = {
    getKtx2Loader: () => null, clearSandboxPreview: vi.fn(), getSandboxProtectedTextures: () => new Set(),
    mountSandboxPreviewPart: vi.fn(), setCameraAngle: vi.fn(),
  };
  const engineRef = { current: engine as unknown as StudioEngine };
  const bytes = makeGlb({ nodes: [{ name: 'mate_primary',
    extras: { role: 'mate', mountInterface: 'cooler.cpu.v1', assetSpecVersion: '2.0' } }] });
  // Lets every pending promise (including GLB parsing) run before React commits the close.
  const settle = () => new Promise(resolve => setTimeout(resolve, 60));
  const deferred = <T,>() => {
    let resolve!: (value: T) => void;
    return { promise: new Promise<T>(done => { resolve = done; }), resolve };
  };
  const response = (blob: () => Promise<Blob>) => ({ ok: true, status: 200, json: async () => DRAFT, blob });

  // The real sandbox hook is wired in, so "mounted" means the engine was asked to mount.
  function Harness() {
    sandbox = useSandboxPreview({ engineRef, catalogParts: [], activeCaseName: 'c', patchConfig: vi.fn(), showToast: vi.fn() });
    draft = useDraftPreview({
      engineReady: true, onPreviewModel: sandbox.previewModelFile, onExitPreview: sandbox.closeModelFile, showToast: vi.fn(),
    });
    return draft.active ? <DraftPreviewBanner submission={draft.draftSubmission} loading={draft.loading} busy={draft.busy}
      error={draft.error} onPublish={vi.fn()} onDiscard={vi.fn()} onClose={draft.closePreview} /> : null;
  }

  let buffer: ReturnType<typeof deferred<ArrayBuffer>>;
  beforeEach(() => {
    engine.mountSandboxPreviewPart.mockReturnValue(true);
    window.history.replaceState(null, '', '/?preview=draft12345');
    buffer = deferred();
    vi.spyOn(File.prototype, 'arrayBuffer').mockImplementation(() => buffer.promise);
  });
  afterEach(() => vi.restoreAllMocks());

  async function closeThen(resolveLate: () => void) {
    await act(async () => {
      // Called outside a DOM event, so React only commits when act() ends: after the late result.
      // Effect cleanup cannot help here; only a synchronous cancel can.
      draft.closePreview();
      resolveLate();
      await settle();
    });
    expect(engine.mountSandboxPreviewPart).not.toHaveBeenCalled();
    expect(sandbox.sandboxReport).toBeNull();
    expect(host.querySelector('.draft-preview-banner')).toBeNull();
    expect(window.location.search).toBe('');
  }

  it('mounts when nothing interrupts it', async () => {
    buffer.resolve(bytes);
    request.mockResolvedValue(response(async () => new Blob(['x'])));
    await render(<Harness />);
    await act(settle);
    expect(engine.mountSandboxPreviewPart).toHaveBeenCalledTimes(1);
  });

  it.each([['aio_rad', true], ['aio', false]] as const)('mounts %s on its own socket', async (category, radiator) => {
    window.history.replaceState(null, '', '/');
    buffer.resolve(bytes);
    await render(<Harness />);
    await act(() => sandbox.previewModelFile(new File([], 'a.glb'), category, () => false));
    expect(engine.mountSandboxPreviewPart).toHaveBeenCalledTimes(1);
    const [target, , , onRadiatorSocket] = engine.mountSandboxPreviewPart.mock.calls[0];
    expect([target, onRadiatorSocket]).toEqual(['cooler', radiator]);
  });

  it('ignores metadata that arrives after close', async () => {
    buffer.resolve(bytes);
    const metadata = deferred<unknown>();
    request.mockReturnValueOnce(metadata.promise);
    await render(<Harness />);
    await closeThen(() => metadata.resolve(response(async () => new Blob(['x']))));
    expect(request).toHaveBeenCalledTimes(1);
  });

  it('ignores a file body that arrives after close', async () => {
    buffer.resolve(bytes);
    const body = deferred<Blob>();
    request.mockResolvedValue(response(() => body.promise));
    await render(<Harness />);
    expect(request).toHaveBeenCalledTimes(2);
    await closeThen(() => body.resolve(new Blob(['x'])));
  });

  it('does not mount when validation finishes after close', async () => {
    request.mockResolvedValue(response(async () => new Blob(['x'])));
    await render(<Harness />);
    expect(File.prototype.arrayBuffer).toHaveBeenCalledTimes(1);
    await closeThen(() => buffer.resolve(bytes));
  });

  it('closeModelFile alone cancels a preview in flight', async () => {
    window.history.replaceState(null, '', '/');
    await render(<Harness />);
    await act(async () => {
      const pending = sandbox.previewModelFile(new File([], 'a.glb'), 'cooler', () => false);
      sandbox.closeModelFile();
      buffer.resolve(bytes);
      await pending;
    });
    expect(engine.mountSandboxPreviewPart).not.toHaveBeenCalled();
    expect(sandbox.sandboxReport).toBeNull();
  });

  it('does not mount when validation finishes after unmount', async () => {
    request.mockResolvedValue(response(async () => new Blob(['x'])));
    await render(<Harness />);
    await render(null);
    buffer.resolve(bytes);
    await act(settle);
    expect(engine.mountSandboxPreviewPart).not.toHaveBeenCalled();
  });

  it('gives up on a hung download after 30 seconds', async () => {
    vi.useFakeTimers();
    try {
      request.mockResolvedValueOnce(response(async () => new Blob()));
      request.mockImplementationOnce((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
        init.signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
      }));
      await render(<Harness />);
      await act(async () => vi.advanceTimersByTimeAsync(29_000));
      expect(draft.loading).toBe(true);
      await act(async () => vi.advanceTimersByTimeAsync(1_000));
      expect(draft.loading).toBe(false);
      expect(host.querySelector('[role="alert"]')!.textContent).toContain('시간이 너무 오래');
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it.each(['short', '', 'bad%20id%20here'])('reports the invalid link ?preview=%s and clears it on close', async (id) => {
    window.history.replaceState(null, '', `/?case=lp-p8&preview=${id}`);
    await render(<Harness />);
    expect(host.querySelector('[role="alert"]')!.textContent).toContain('링크가 올바르지 않습니다');
    expect(request).not.toHaveBeenCalled();
    await click('닫기');
    expect(host.querySelector('.draft-preview-banner')).toBeNull();
    expect(window.location.search).toBe('?case=lp-p8');
  });
});

it('labels API token submissions and drafts in the queue', async () => {
  reply({ items: [DRAFT], total: 1, limit: 20, offset: 0 });
  await render(<SubmissionQueue connected refresh={vi.fn()} />);
  expect(host.querySelector('[data-testid="submission-badges"]')!.textContent).toContain('API 토큰');
  expect(host.querySelector('article .verdict-pill.warn')!.textContent).toBe('드래프트');
});

it('routes only the currently published case asset to the catalog', () => {
  const cases = [{ id: 'era', glbUrl: 'era.glb' }];
  const entry = { status: 'approved', category: 'case', publishedGlbUrl: 'era.glb' } as const;
  expect(publishedCaseId(entry, cases)).toBe('era');
  expect(publishedCaseId({ ...entry, status: 'draft' }, cases)).toBeUndefined();
  expect(publishedCaseId({ ...entry, publishedGlbUrl: 'older.glb' }, cases)).toBeUndefined();
  expect(publishedCaseId({ ...entry, category: 'gpu' }, cases)).toBeUndefined();
});
