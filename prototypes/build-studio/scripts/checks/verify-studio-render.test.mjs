import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { checkTarget, hasVisibleContent, mayReceiveToken } from './verify-studio-render.mjs';

test('only Studio and loopback may receive preview credentials', () => {
  for (const url of ['https://sffwiki.org/build-studio/', 'http://127.0.0.1:8080/', 'http://[::1]/']) {
    assert.equal(mayReceiveToken(url), true);
  }
  for (const url of ['https://example.org/', 'https://sffwiki.org.example.org/', 'http://sffwiki.org/']) {
    assert.equal(mayReceiveToken(url), false);
  }
});

test('bad usage returns JSON and exit 64 without echoing credentials', () => {
  const script = fileURLToPath(new URL('./verify-studio-render.mjs', import.meta.url));
  const result = spawnSync(process.execPath, [script, '--json', '--url', 'https://user:secret@example.org/'],
    { encoding: 'utf8' });
  assert.equal(result.status, 64);
  assert.equal(JSON.parse(result.stdout).ok, false);
  assert.doesNotMatch(result.stdout + result.stderr, /secret/);
});

test('preview auth requires the exact base path and another model cannot pass a case preview', async (t) => {
  const baseUrl = 'https://sffwiki.org/build-studio/';
  const previewId = 'abcdefgh';
  const draft = baseUrl + 'api/studio/submissions/' + previewId;
  const continued = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, draft);
    assert.equal(options.redirect, 'error');
    assert.equal(options.headers.Authorization, 'Bearer secret');
    return Response.json({ category: 'case' });
  });
  const browser = {
    async call(method, params) {
      if (method === 'Page.navigate' && params.url !== 'about:blank') {
        for (const url of [draft, draft + '/file', draft.replace('/build-studio/', '/other/')]) {
          this.onEvent('Fetch.requestPaused', { requestId: url, request: { url, method: 'GET', headers: {} } });
        }
        this.onEvent('Network.responseReceived', { requestId: '1', response: { status: 200, url: baseUrl + 'default.glb' } });
        this.onEvent('Network.loadingFinished', { requestId: '1' });
      }
      if (method === 'Fetch.continueRequest') continued.push(params.headers);
      if (method === 'Page.captureScreenshot') return { data: '' };
      return {};
    },
    async evaluate() { return null; },
  };
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'verify-test-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const result = await checkTarget(browser, { baseUrl, previewId, url: baseUrl, needsModel: true },
    { 'timeout-ms': 0, 'wait-ms': 0, 'out-dir': dir, format: 'png' }, 'secret');
  assert.deepEqual(continued.map((headers) => headers.length), [1, 1, 0]);
  assert.ok(result.issues.some(({ kind }) => kind === 'model'));
});

test('an error message on the page fails even when the model downloaded and the canvas has content', async (t) => {
  const url = 'https://sffwiki.org/build-studio/?case=broken';
  const browser = {
    async call(method, params) {
      if (method === 'Page.navigate' && params.url === url) {
        this.onEvent('Network.responseReceived', { requestId: '1', response: { status: 200, url: 'https://cdn.example/a.glb' } });
        this.onEvent('Network.loadingFinished', { requestId: '1' });
      }
      return { data: '' };
    },
    async evaluate(expression) {
      if (expression.includes('role="alert"')) return this.errors;
      if (expression.includes('readyState')) return true;
      return { width: 10, height: 10, webgl: true, contextLost: false, lumaStdDev: 60, colors: 900 };
    },
  };
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'verify-test-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const check = () => checkTarget(browser, { name: 'case', url, needsModel: true },
    { 'timeout-ms': 5000, 'wait-ms': 0, 'out-dir': dir, format: 'png' }, '');
  browser.errors = [];
  assert.deepEqual((await check()).issues, []);
  browser.errors = ['Unexpected token'];
  assert.deepEqual((await check()).issues, [{ kind: 'page', message: 'Unexpected token' }]);
});

test('visible content is told apart from a flat canvas and the empty backdrop', () => {
  assert.equal(hasVisibleContent({ lumaStdDev: 62, colors: 9 }), true);
  assert.equal(hasVisibleContent({ lumaStdDev: 0, colors: 1 }), false);
  assert.equal(hasVisibleContent({ lumaStdDev: 9.1, colors: 3053 }), true); // the darkest bundled case
  assert.equal(hasVisibleContent({ lumaStdDev: 2.2, colors: 24 }), false); // the backdrop without a model
});
