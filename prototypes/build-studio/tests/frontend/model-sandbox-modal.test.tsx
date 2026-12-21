// @vitest-environment jsdom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ModelSandboxModal } from '../../src/components/ModelSandboxModal';
import type { GlbValidationReport } from '../../src/engine/domain/glbValidator';
import { makeGlb } from './glb-fixture';

const host = document.createElement('div');
let root: ReturnType<typeof createRoot>;
const refresh = vi.fn();
const request = vi.fn();
const meRequest = vi.fn();
const MEMBER = {
  authenticated: true, username: 'Assembler', userId: 42, groups: ['user'], canUpload: true,
  canPublishImmediately: true, pending: false, blocked: false, reason: null, authRequired: true, authUnavailable: false,
  loginUrl: 'https://sffwiki.org/index.php?title=Special:UserLogin',
  signupUrl: 'https://sffwiki.org/index.php?title=Special:CreateAccount',
};
const ANON = { ...MEMBER, authenticated: false, username: null, userId: null, groups: [], canUpload: false,
  canPublishImmediately: false, reason: 'login_required' };
const PENDING = { ...MEMBER, username: 'Newbie', groups: ['user', 'pending'], canUpload: true,
  canPublishImmediately: false, pending: true, reason: 'approval_pending' };
let me: unknown = MEMBER;
const url = 'https://sffwiki.org/index.php/Test';
const submission = {
  id: 'sub123', fileName: 'cooler.glb', status: 'pending', category: 'cooler',
  wikiTitle: 'Test', wikiUrl: url, author: 'Tester', fileSizeBytes: 900,
  createdAt: '2026-01-01T00:00:00Z', validation: { verdict: 'pass', metrics: { triangles: 1 } },
};

function Harness({ connected }: { connected: boolean }) {
  const [report, setReport] = useState<GlbValidationReport | null>(null);
  return <ModelSandboxModal open caseName="Demo" catalogParts={[]} apiConnected={connected}
    cases={[{ id: 'case', name: 'Box', wikiTitle: 'Test', dimensionsMm: [170, 30, 170] }]}
    report={report} onReportChange={setReport} previewActive={false}
    getKtx2Loader={() => null} onMountPreview={vi.fn()} onClearPreview={vi.fn()}
    onClose={vi.fn()} onCopyToast={vi.fn()} onRefreshCatalog={refresh}
    sandboxRotDeg={[0, 0, 0]} sandboxOffsetMm={[0, 0, 0]} />;
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  me = MEMBER;
  meRequest.mockImplementation(async () => ({ ok: true, status: 200, json: async () => me }));
  // /api/studio/me is answered separately so request.mock.calls only holds the other API calls.
  vi.stubGlobal('fetch', (path: string, init?: RequestInit) =>
    String(path).includes('/api/studio/me') ? meRequest(path, init) : request(path, init));
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

function reply(data: unknown, status = 200) {
  request.mockResolvedValueOnce({ ok: status < 400, status, json: async () => data });
}

const render = (connected = true) => act(async () => root.render(<Harness connected={connected} />));
function button(text: string) {
  const found = Array.from(host.querySelectorAll('button')).find(b => b.textContent?.trim() === text);
  if (!found) throw new Error('Button missing ' + text + ' in ' + host.textContent);
  return found;
}
const click = (text: string) => act(async () => button(text).click());
const submit = 'SFFWiki에 3D 모델 제출';

async function input(value: string, selector = 'input[aria-label="SFFWiki 문서 제목"]') {
  const field = host.querySelector(selector)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(field, value);
    field.dispatchEvent(new Event(field instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }));
  });
}

const coolerGlb = () =>
  makeGlb({
    nodes: [
      {
        name: 'mate_primary',
        extras: { role: 'mate', mountInterface: 'cooler.cpu.v1', assetSpecVersion: '2.0' },
      },
    ],
  });

async function upload() {
  const bytes = coolerGlb();
  const file = new File([bytes], 'cooler.glb');
  Object.defineProperty(file, 'arrayBuffer', { value: async () => bytes });
  const field = host.querySelector('input[type=file]')!;
  Object.defineProperty(field, 'files', { value: [file], configurable: true });
  await act(async () => { field.dispatchEvent(new Event('change', { bubbles: true })); });
  expect(host.textContent).toContain('PASS');
}

const publish = '즉시 게시하기';
const publishUpdate = '수정 모델 즉시 게시하기';

async function verified(page: Record<string, unknown> = {}) {
  await render();
  await input('alias');
  reply({ exists: true, wikiTitle: 'Test', wikiUrl: url, specs: { heightMm: 30 }, hasExistingModel: false, ...page });
  await click('문서 존재 확인');
  expect(request.mock.calls[0][0]).toContain('/api/studio/wiki/verify?title=alias&category=cooler');
  expect(host.querySelector<HTMLInputElement>('input[placeholder=H]')?.value).toBe('30');
  await upload();
}

it('switches tabs and lets an approved member publish a product whose wiki page is still missing', async () => {
  await render();
  await click('부품 호환성 규칙');
  expect(host.textContent).toContain('socket_cooler_cpu');
  reply({ items: [], total: 0 });
  await click('제출 현황');
  expect(request.mock.calls[0][0]).toContain('/api/studio/submissions');
  await click('검수 · 직접 업로드');
  await input('Test');
  reply({ exists: false, wikiTitle: 'Test', createUrl: url + '?action=edit', hasExistingModel: false });
  await click('문서 존재 확인');
  await upload();
  const notice = host.querySelector('[data-testid="missing-page-notice"]')!;
  expect(notice.textContent).toContain('최소 초안 문서가 자동 생성');
  expect(notice.querySelector('a')?.href).toBe(url + '?action=edit');
  expect(button(publish).disabled).toBe(false);
});

it('blocks submission while the wiki cannot be checked', async () => {
  await render();
  await input('Test');
  reply({ exists: false, wikiTitle: 'Test', reason: 'SFFWiki 문서 존재 여부를 확인할 수 없습니다.' });
  await click('문서 존재 확인');
  await upload();
  expect(host.textContent).toContain('SFFWiki 문서 존재 여부를 확인할 수 없습니다.');
  expect(button(publish).disabled).toBe(true);
});

it('publishes the verified canonical title and binary file using multipart form data', async () => {
  await verified();
  reply({ ...submission, status: 'approved' }, 201);
  await click(publish);
  const [path, init] = request.mock.calls.at(-1)!;
  expect(path).toMatch(/\/api\/studio\/submissions$/);
  expect(init.method).toBe('POST');
  expect(new Headers(init.headers).has('Content-Type')).toBe(false);
  expect(init.body).toBeInstanceOf(FormData);
  expect(init.body.get('file').name).toBe('cooler.glb');
  expect(init.body.get('wikiTitle')).toBe('Test');
  expect(init.body.get('category')).toBe('cooler');
  expect(init.body.get('suggestedRotDeg')).toBe('[0,0,0]');
  expect(init.body.get('author')).toBe('Assembler');
  expect(init.body.get('submissionType')).toBe('new');
  expect(init.body.get('sourceChannel')).toBe('web_upload');
  expect(init.body.has('note')).toBe(false);
  expect(init.credentials).toBe('same-origin');
  expect(new Headers(init.headers).get('X-Studio-Client')).toBe('web');
  expect(refresh).toHaveBeenCalledTimes(1);
  expect(host.textContent).toContain('게시 완료 · sub123');
  expect(host.querySelector('textarea')).toBeNull();
  await input('other');
  expect(button(publish).disabled).toBe(true);
});

it('steers between new and update modes for products with or without a model', async () => {
  const existing = { hasExistingModel: true, existingGlbUrl: '/models/Test.glb', existingPreviewUrl: '/previews/Test.webp' };
  await verified(existing);
  expect(host.querySelector('[data-testid="mode-conflict"]')?.textContent).toContain('이미 3D 모델이 등록된 제품입니다');
  expect(button(publish).disabled).toBe(true);
  expect(host.textContent).toContain('기존 모델 수정 모드로 전환 필요');
  await click('기존 모델 수정으로 전환');
  expect(button('기존 모델 수정').getAttribute('aria-pressed')).toBe('true');
  const card = host.querySelector('[data-testid="existing-model"]')!;
  expect(card.querySelector('img')?.getAttribute('src')).toBe('/previews/Test.webp');
  const download = card.querySelector('a')!;
  expect(download.getAttribute('href')).toBe('/models/Test.glb');
  expect(download.textContent).toContain('현재 .glb 다운로드');
  expect(button(publishUpdate).disabled).toBe(false);
  reply({ ...submission, status: 'approved', submissionType: 'update' }, 201);
  await click(publishUpdate);
  expect(request.mock.calls.at(-1)![1].body.get('submissionType')).toBe('update');

  // A product without a model in update mode offers to switch back.
  await input('fresh');
  reply({ exists: true, wikiTitle: 'Fresh', wikiUrl: url, specs: {}, hasExistingModel: false });
  await click('문서 존재 확인');
  expect(host.querySelector('[data-testid="mode-conflict"]')?.textContent).toContain('아직 3D 모델이 등록되지 않은 제품');
  await click('신규 모델 제출로 전환');
  expect(button('신규 모델 제출').getAttribute('aria-pressed')).toBe('true');
});

it('lists products with registered models for quick update selection', async () => {
  await act(async () => root.render(<ModelSandboxModal open caseName="Demo" apiConnected
    catalogParts={[
      { id: 'nh', category: 'cooler', name: 'NH-L9a', brand: 'Noctua', wikiTitle: 'Noctua NH-L9a', glbUrl: '/models/NH.glb' },
      { id: 'plain', category: 'cooler', name: 'Plain', brand: 'X', wikiTitle: 'Plain Cooler' },
    ] as never}
    cases={[]} report={null} onReportChange={vi.fn()} previewActive={false}
    getKtx2Loader={() => null} onMountPreview={vi.fn()} onClearPreview={vi.fn()}
    onClose={vi.fn()} onCopyToast={vi.fn()} onRefreshCatalog={refresh}
    sandboxRotDeg={[0, 0, 0]} sandboxOffsetMm={[0, 0, 0]} />));
  expect(host.querySelector('[data-testid="existing-model-picker"]')).toBeNull();
  await click('기존 모델 수정');
  const picker = host.querySelector('[data-testid="existing-model-picker"]')!;
  expect(Array.from(picker.querySelectorAll('button')).map(b => b.textContent)).toEqual(['Noctua NH-L9a']);
  reply({ exists: true, wikiTitle: 'Noctua NH-L9a', wikiUrl: url, specs: {}, hasExistingModel: true,
    existingGlbUrl: '/models/NH.glb' });
  await click('Noctua NH-L9a');
  expect(request.mock.calls.at(-1)![0]).toContain('title=Noctua+NH-L9a');
  expect(host.querySelector('[data-testid="existing-model"]')).not.toBeNull();
});

it('copies the GPT plugin request and keeps the Codex prompt in sync with product, size and mode', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
  await verified({ hasExistingModel: true, existingGlbUrl: '/models/Test.glb' });
  await click('기존 모델 수정으로 전환');
  await click('ChatGPT 요청 문구 복사');
  const gpt = writeText.mock.calls.at(-1)![0] as string;
  expect(gpt).toContain('"Test"');
  expect(gpt).toContain('submission_type="update", publish=true');
  await click('Codex 프롬프트 복사');
  const codex = writeText.mock.calls.at(-1)![0] as string;
  expect(codex).toContain('SFFWiki 문서명: Test');
  expect(codex).toContain('기존 3D 모델 수정 (교체 제출');
  expect(codex).toContain('/models/Test.glb');
  expect(codex).toContain('× 30 mm');
  expect(codex).toContain('여기에 제품 사진');
  await click('프롬프트 보기·편집');
  const preview = host.querySelector<HTMLTextAreaElement>('textarea[aria-label="표준 모델링 프롬프트"]');
  expect(preview?.value).toBe(codex);
});

it('converts non-GLB modeling files on the server and validates the result', async () => {
  const bytes = coolerGlb();
  const converted = new Blob([bytes]);
  Object.defineProperty(converted, 'arrayBuffer', { value: async () => bytes });
  await verified();
  request.mockResolvedValueOnce({
    ok: true, status: 200, blob: async () => converted,
    headers: new Headers({ 'X-Converted-From': '.stl', 'X-Auto-Mate-Primary': 'true' }),
  });
  const original = File;
  // jsdom File loses arrayBuffer overrides; return the converted GLB bytes for the new File.
  vi.stubGlobal('File', class extends original {
    constructor(parts: BlobPart[], name: string, options?: FilePropertyBag) {
      super(parts, name, options);
      if (name.endsWith('.glb')) Object.defineProperty(this, 'arrayBuffer', { value: async () => bytes });
    }
  });
  const stl = new original([new Uint8Array([1, 2, 3])], 'my part.stl');
  const field = host.querySelector('input[type=file]')!;
  expect(field.getAttribute('accept')).toBe('.glb,.blend,.fbx,.obj,.stl,.ply,.gltf');
  Object.defineProperty(field, 'files', { value: [stl], configurable: true });
  await act(async () => { field.dispatchEvent(new Event('change', { bubbles: true })); });
  await act(async () => { await new Promise(r => setTimeout(r, 0)); });
  const [path, init] = request.mock.calls.at(-1)!;
  expect(path).toMatch(/\/api\/studio\/convert$/);
  expect(init.body.get('category')).toBe('cooler');
  expect(init.body.get('file').name).toBe('my part.stl');
  expect(new Headers(init.headers).get('X-Studio-Client')).toBe('web');
  expect(host.querySelector('[data-testid="convert-info"]')?.textContent).toContain('.stl → .glb 자동 변환 완료');
  expect(host.textContent).toContain('my_part.glb');
  expect(host.textContent).toContain('PASS');
  expect(button(publish).disabled).toBe(false);
});

it('reports converter outages without enabling submission', async () => {
  await verified();
  reply({ detail: { code: 'converter_unavailable', message: '변환 서버(Blender)가 응답하지 않습니다.' } }, 503);
  const field = host.querySelector('input[type=file]')!;
  Object.defineProperty(field, 'files', { value: [new File(['x'], 'part.obj')], configurable: true });
  await act(async () => { field.dispatchEvent(new Event('change', { bubbles: true })); });
  await act(async () => { await new Promise(r => setTimeout(r, 0)); });
  expect(host.textContent).toContain('변환 서버(Blender)가 응답하지 않습니다.');
  expect(button(publish).disabled).toBe(true);
});

it('preserves structured 422 guidance and suppresses unsafe create links', async () => {
  await verified();
  reply({ detail: { code: 'glb_validation_failed', message: '서버 검수 실패',
    validation: { checks: [{ severity: 'fail', detail: '서버 치수 오류' }] } } }, 422);
  await click(publish);
  expect(host.textContent).toContain('서버 검수 실패 · 서버 치수 오류');
  reply({ detail: { code: 'model_already_exists', message: '이미 3D 모델이 등록된 제품입니다.',
    existingGlbUrl: '/models/Test.glb' } }, 422);
  await click(publish);
  expect(host.querySelector('[data-testid="mode-conflict"]')).not.toBeNull();
  expect(button(publish).disabled).toBe(true);
  await click('기존 모델 수정으로 전환');
  reply({ detail: { code: 'wiki_page_required', message: '문서 필요', createUrl: 'javascript:alert(1)' } }, 422);
  await click(publishUpdate);
  expect(Array.from(host.querySelectorAll('a')).some(a => a.getAttribute('href')?.startsWith('javascript'))).toBe(false);
});

it('matches offline cases and never enables server submission', async () => {
  await render(false);
  await input('case', 'select');
  await input('Test');
  await click('문서 존재 확인');
  expect(host.textContent).toContain('로컬 일치');
  expect(host.querySelector<HTMLInputElement>('input[placeholder=W]')?.value).toBe('170');
  expect(button(submit).disabled).toBe(true);
  expect(request).not.toHaveBeenCalled();
  expect(meRequest).not.toHaveBeenCalled();
});

it('shows the verified SFFWiki account instead of a free-form author field', async () => {
  await verified();
  expect(meRequest).toHaveBeenCalledOnce();
  expect(meRequest.mock.calls[0][1].credentials).toBe('same-origin');
  expect(host.querySelector('[data-testid="verified-author"]')?.textContent).toContain('Assembler (SFFWiki 인증 계정)');
  expect(host.textContent).not.toContain('작성자 (선택)');
  const banner = host.querySelector('[data-testid="studio-auth-banner"]')!.textContent;
  expect(banner).toContain('SFFWiki 인증 계정 (Assembler)');
  expect(banner).toContain('즉시 게시');
});

it('requires an SFFWiki login and offers login/signup links', async () => {
  me = ANON;
  await render();
  const banner = host.querySelector('[data-testid="studio-auth-banner"]')!;
  expect(banner.textContent).toContain('SFFWiki 로그인');
  const links = Array.from(banner.querySelectorAll('a')).map(a => [a.textContent, a.href]);
  expect(links).toEqual([
    ['SFFWiki 로그인 ↗', 'https://sffwiki.org/index.php?title=Special:UserLogin'],
    ['회원가입 ↗', 'https://sffwiki.org/index.php?title=Special:CreateAccount'],
  ]);
  await input('alias');
  reply({ exists: true, wikiTitle: 'Test', wikiUrl: url, specs: { heightMm: 30 } });
  await click('문서 존재 확인');
  await upload();
  expect(button(submit).disabled).toBe(true);
  expect(host.textContent).toContain('SFFWiki 로그인 필요');
  expect(host.querySelector('[data-testid="verified-author"]')).toBeNull();

  me = MEMBER;
  await click('로그인 상태 다시 확인');
  expect(meRequest).toHaveBeenCalledTimes(2);
  expect(button(publish).disabled).toBe(false);
  expect(host.querySelector('[data-testid="verified-author"]')?.textContent).toContain('Assembler');
});

it('lets pending accounts submit to the review queue only', async () => {
  me = PENDING;
  await render();
  await input('alias');
  reply({ exists: false, wikiTitle: 'New Cooler', specs: {}, hasExistingModel: false });
  await click('문서 존재 확인');
  await upload();
  const banner = host.querySelector('[data-testid="studio-auth-banner"]')!;
  expect(banner.textContent).toContain('승인 대기(pending) 계정');
  expect(banner.textContent).toContain('검수 제출만 가능합니다(관리자 승인 후 공개)');
  expect(banner.querySelector('a')).toBeNull();
  expect(host.querySelector('[data-testid="missing-page-notice"]')?.textContent).toContain('검수 대기열로 접수');
  expect(host.querySelector('[data-testid="upload-methods"]')?.textContent).toContain('검수 대기열로 제출');
  expect(button('검수 제출하기').disabled).toBe(false);
  reply({ ...submission, wikiPageMissing: true }, 201);
  await click('검수 제출하기');
  expect(host.textContent).toContain('제출 완료 · sub123 · 검수 대기');
});

it('refreshes the login state when the session expires during submission', async () => {
  await verified();
  me = ANON;
  reply({ detail: { code: 'login_required', message: '3D 모델을 업로드하려면 SFFWiki에 로그인해야 합니다.' } }, 401);
  await click(publish);
  expect(host.textContent).toContain('로그인 세션이 만료되었거나');
  expect(meRequest).toHaveBeenCalledTimes(2);
  expect(button(submit).disabled).toBe(true);
  expect(host.querySelector('[data-testid="studio-auth-banner"] a')).not.toBeNull();
});

it('labels submissions by work type, channel and missing wiki page', async () => {
  await render();
  reply({ items: [
    { ...submission, submissionType: 'update', sourceChannel: 'gpt_plugin', wikiPageMissing: true },
    { ...submission, id: 'sub456' },
  ], total: 2 });
  await click('제출 현황');
  const badges = Array.from(host.querySelectorAll('[data-testid="submission-badges"]')).map(b => b.textContent);
  expect(badges).toEqual(['기존 모델 수정GPT 플러그인문서 미생성', '신규직접 업로드']);
});

it('copies a v2 modeling prompt and builds the datum guide', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
  await render();
  expect(host.querySelector('[data-guide]')?.getAttribute('data-guide')).toBe('on');
  const nodes = () => host.querySelector('[data-guide-nodes]')?.getAttribute('data-guide-nodes') ?? '';
  expect(nodes()).toContain('datum_plane');
  expect(nodes()).toContain('axis_gizmo');
  expect(nodes()).toContain('am5_ihs');
  expect(host.textContent).toContain('+Y 상단');
  expect(host.textContent).toContain('+Z 전면');
  expect(host.textContent).toContain('-X 창/좌측');
  await click('v2 데이텀 가이드');
  expect(host.querySelector('[data-guide]')?.getAttribute('data-guide')).toBe('off');
  expect(nodes()).toContain('growth_arrow');
  await input('mobo', 'select');
  expect(nodes()).toContain('itx_outline');
  expect(nodes()).toContain('itx_hole');
  await click('표준 모델링 프롬프트');
  const preview = () => host.querySelector<HTMLTextAreaElement>('textarea[aria-label="표준 모델링 프롬프트"]');
  expect(preview()?.value).toContain('mate_primary');
  expect(preview()?.value).toContain('assetSpecVersion: "2.0"');
  expect(preview()?.value).toContain('mobo.atx_family.v1');
  expect(host.querySelector('pre')?.textContent).toContain('socket_cooler_cpu');
  await input('B850-I', 'input[aria-label="제품명"]');
  expect(preview()?.value).toContain('B850-I');
  await click('프롬프트 복사');
  expect(writeText.mock.calls[0][0]).toContain('mate_primary');
  expect(host.textContent).toContain('복사됨');
});

it('hides admin review controls by default', async () => {
  await render();
  reply({ items: [], total: 0 });
  await click('제출 현황');
  expect(host.querySelector('details')).toBeNull();
});

it('reviews pending submissions with a token when ?admin=1 and refreshes the catalog on approval', async () => {
  window.history.replaceState(null, '', '/?admin=1');
  try {
    await render();
    reply({ items: [submission], total: 1 });
    await click('제출 현황');
    expect(host.querySelector('details')).not.toBeNull();
    reply({ items: [submission], total: 1 });
    await input('temporary', 'input[type=password]');
    reply({ ...submission, status: 'approved' });
    reply({ items: [], total: 0 });
    await click('승인');
    const approveCall = request.mock.calls.find(([path]) => String(path).includes('/approve'));
    expect(approveCall).toBeTruthy();
    const [path, init] = approveCall!;
    expect(path).toContain('/api/studio/submissions/sub123/approve');
    expect(init.headers['X-Studio-Admin-Token']).toBe('temporary');
    expect(refresh).toHaveBeenCalledOnce();
  } finally {
    window.history.replaceState(null, '', '/');
  }
});
