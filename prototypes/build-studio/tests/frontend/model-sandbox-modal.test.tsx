// @vitest-environment jsdom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ModelSandboxModal } from '../../src/components/ModelSandboxModal';
import type { GlbValidationReport } from '../../src/engine/glbValidator';
import { makeGlb } from './glb-fixture';

const host = document.createElement('div');
let root: ReturnType<typeof createRoot>;
const refresh = vi.fn();
const request = vi.fn();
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
  vi.stubGlobal('fetch', request);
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

async function verified() {
  await render();
  await input('alias');
  reply({ exists: true, wikiTitle: 'Test', wikiUrl: url, specs: { heightMm: 30 }, hasExistingModel: true });
  await click('문서 존재 확인');
  expect(request.mock.calls[0][0]).toContain('/api/studio/wiki/verify?title=alias&category=cooler');
  expect(host.textContent).toContain('기존 3D 모델 교체');
  expect(host.querySelector<HTMLInputElement>('input[placeholder=H]')?.value).toBe('30');
  await upload();
  expect(button(submit).disabled).toBe(false);
}

it('switches tabs, shows page creation guidance and blocks submission even with an eligible file', async () => {
  await render();
  await click('부품 호환성 규칙');
  expect(host.textContent).toContain('socket_cooler_cpu');
  reply({ items: [], total: 0 });
  await click('제출 현황');
  expect(request.mock.calls[0][0]).toContain('/api/studio/submissions');
  await click('검수 · 직접 업로드');
  await input('Test');
  reply({ exists: false, wikiTitle: 'Test', createUrl: url + '?action=edit' });
  await click('문서 존재 확인');
  await upload();
  expect(host.textContent).toContain('모델링이 존재하는 제품은 반드시 SFFWiki 문서가 먼저 존재해야 합니다.');
  expect(host.querySelector('a')?.href).toBe(url + '?action=edit');
  expect(button(submit).disabled).toBe(true);
});

it('submits the verified canonical title and binary file using multipart form data', async () => {
  await verified();
  reply(submission, 201);
  await click(submit);
  const [path, init] = request.mock.calls.at(-1)!;
  expect(path).toMatch(/\/api\/studio\/submissions$/);
  expect(init.method).toBe('POST');
  expect(new Headers(init.headers).has('Content-Type')).toBe(false);
  expect(init.body).toBeInstanceOf(FormData);
  expect(init.body.get('file').name).toBe('cooler.glb');
  expect(init.body.get('wikiTitle')).toBe('Test');
  expect(init.body.get('category')).toBe('cooler');
  expect(init.body.get('suggestedRotDeg')).toBe('[0,0,0]');
  expect(host.textContent).toContain('sub123 · 검수 대기');
  await input('other');
  expect(button(submit).disabled).toBe(true);
});

it('preserves structured 422 guidance and suppresses unsafe create links', async () => {
  await verified();
  reply({ detail: { code: 'glb_validation_failed', message: '서버 검수 실패',
    validation: { checks: [{ severity: 'fail', detail: '서버 치수 오류' }] } } }, 422);
  await click(submit);
  expect(host.textContent).toContain('서버 검수 실패 · 서버 치수 오류');
  reply({ detail: { code: 'wiki_page_required', message: '문서 필요', createUrl: 'javascript:alert(1)' } }, 422);
  await click(submit);
  expect(button(submit).disabled).toBe(true);
  expect(host.querySelector('a')).toBeNull();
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
