#!/usr/bin/env node
/**
 * Opens Build Studio pages in headless Chrome over CDP, saves a screenshot of each and fails when the
 * render is broken. Node 22+ built-ins only. Run with --help for usage.
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';

const DEFAULT_BASE = 'https://sffwiki.org/build-studio/';
const EXIT = { ok: 0, failed: 1, usage: 64 };
const CDP_TIMEOUT_MS = 30_000;
/** With no request for this long, whatever is still missing is not coming. */
const STALLED_MS = 8_000;
/**
 * Without a model the canvas still shows its backdrop: a soft gradient with a luma stddev near 2. The darkest
 * bundled case on that backdrop measures 9.
 */
const MIN_LUMA_STDDEV = 5;
export function hasVisibleContent(canvas) {
  return canvas.lumaStdDev >= MIN_LUMA_STDDEV && canvas.colors >= 2;
}

const HELP = `Usage: node scripts/checks/verify-studio-render.mjs [targets] [options]

Targets (repeatable, at least one):
  --url <url>          Any Build Studio page
  --case <id>          Case page on the base URL
  --preview <id>       Draft or submission preview (?preview=<id>) on the base URL.
                       Private drafts need SFFWIKI_TOKEN (scope models:read or models:submit).
                       Studio does not mount a case draft, so cases open in the embed viewer

Where to look:
  --base-url <url>     Studio address (default ${DEFAULT_BASE})
  --dist <dir>         Serve a local build on a temporary loopback server and use it as the base URL
                       (browser CORS checks are off, because the model CDN only allows the live site)
  --api-base <url>     With --dist: Studio that answers /api/studio, GET only (default ${DEFAULT_BASE})
  --view <embed|studio>  Page used for --case (default embed)

Capture:
  --out-dir <dir>      Screenshot folder (default <tmp>/sffwiki-studio-render)
  --format <png|jpeg|webp>  Screenshot format (default png)
  --width <px>         Viewport width (default 1280)
  --height <px>        Viewport height (default 800)
  --wait-ms <ms>       Settle time once the page and its models have loaded (default 2500)
  --timeout-ms <ms>    Longest wait for the page and its models (default 45000)

Other:
  --chrome <path>      Chrome or Chromium binary (or CHROME_BIN; otherwise auto-detected)
  --json               Print one JSON report to stdout
  -h, --help           Show this help

A page fails on: uncaught exceptions, console.error, HTTP >= 400, failed requests, an error message shown on
the page, a model that did not load, a missing canvas, a lost WebGL context, or a canvas with no visible content.

Exit codes: 0 pass, 1 render, network or console error, 64 bad usage or Chrome not found`;

class UsageError extends Error {}

// --- arguments -----------------------------------------------------------------------------------

function readOptions(argv) {
  const multiple = { type: 'string', multiple: true, default: [] };
  const text = (value) => ({ type: 'string', default: value });
  let values;
  try {
    ({ values } = parseArgs({
      args: argv,
      options: {
        url: multiple, case: multiple, preview: multiple,
        'base-url': { type: 'string' }, dist: { type: 'string' }, 'api-base': { type: 'string' }, view: text('embed'),
        'out-dir': text(path.join(os.tmpdir(), 'sffwiki-studio-render')), format: text('png'),
        width: text('1280'), height: text('800'), 'wait-ms': text('2500'), 'timeout-ms': text('45000'),
        chrome: { type: 'string' }, json: { type: 'boolean', default: false },
        help: { type: 'boolean', short: 'h', default: false },
      },
    }));
  } catch (error) {
    throw new UsageError(error.message);
  }
  if (values.help) return values;

  for (const [key, min, max] of [['width', 200, 7680], ['height', 200, 4320], ['wait-ms', 0, 600_000], ['timeout-ms', 1000, 600_000]]) {
    const number = Number(values[key]);
    if (!Number.isInteger(number) || number < min || number > max) {
      throw new UsageError(`--${key} must be an integer from ${min} to ${max}`);
    }
    values[key] = number;
  }
  if (!['embed', 'studio'].includes(values.view)) throw new UsageError('--view must be embed or studio');
  if (!['png', 'jpeg', 'webp'].includes(values.format)) throw new UsageError('--format must be png, jpeg or webp');
  if (!values.url.length && !values.case.length && !values.preview.length) {
    throw new UsageError('give at least one --url, --case or --preview');
  }
  for (const id of values.preview) {
    if (!/^[A-Za-z0-9_-]{8,24}$/.test(id)) throw new UsageError(`invalid preview id: ${id}`);
  }
  if (values.case.some((id) => !id.trim())) throw new UsageError('--case must not be empty');
  if (values.dist !== undefined) {
    if (values.url.length) throw new UsageError('run --url separately from --dist (CORS is disabled for local builds)');
    if (values['base-url'] !== undefined) throw new UsageError('use either --dist or --base-url');
    if (!fs.existsSync(path.join(values.dist, 'index.html'))) {
      throw new UsageError(`no index.html in ${values.dist} (run npm run build first)`);
    }
  } else if (values['api-base'] !== undefined) {
    throw new UsageError('--api-base only applies to --dist');
  }
  values.url = values.url.map((url) => httpUrl(url, '--url').href);
  values['base-url'] = directoryUrl(values['base-url'] ?? DEFAULT_BASE, '--base-url');
  values['api-base'] = directoryUrl(values['api-base'] ?? DEFAULT_BASE, '--api-base');
  return values;
}

function httpUrl(value, flag) {
  const url = URL.canParse(value) ? new URL(value) : null;
  if (!url || !/^https?:$/.test(url.protocol) || url.username || url.password) {
    throw new UsageError(`${flag} must be an http(s) URL without credentials`);
  }
  return url;
}

function directoryUrl(value, flag) {
  const url = httpUrl(value, flag);
  url.search = url.hash = '';
  if (!url.pathname.endsWith('/')) url.pathname += '/';
  return url.href;
}

function buildTargets(options, baseUrl) {
  const page = (params) => `${baseUrl}?${new URLSearchParams(params)}`;
  const targets = [
    ...options.url.map((url) => ({ name: 'url', url, needsModel: false })),
    ...options.case.map((id) => ({
      name: `case-${id}`, needsModel: true,
      url: page(options.view === 'embed' ? { embed: 'case', autoload: '1', autorotate: '0', case: id } : { case: id }),
    })),
    ...options.preview.map((id) => ({ name: `preview-${id}`, needsModel: true, previewId: id, baseUrl, url: page({ preview: id }) })),
  ];
  const used = new Set();
  for (const target of targets) {
    const base = target.name.replace(/[^\p{L}\p{N}._-]+/gu, '-').slice(0, 80);
    let name = base;
    for (let n = 2; used.has(name); n++) name = `${base}-${n}`;
    used.add(name);
    target.name = name;
  }
  return targets;
}

// --- Chrome --------------------------------------------------------------------------------------

function findChrome(explicit) {
  const requested = explicit ?? process.env.CHROME_BIN;
  if (requested) {
    if (isExecutable(requested)) return requested;
    throw new UsageError(`Chrome is not an executable file: ${requested}`);
  }
  const mac = ['Google Chrome', 'Chromium', 'Google Chrome for Testing', 'Google Chrome Canary'].flatMap((app) =>
    ['/Applications', path.join(os.homedir(), 'Applications')].map((dir) => `${dir}/${app}.app/Contents/MacOS/${app}`));
  const names = ['google-chrome-stable', 'google-chrome', 'chromium', 'chromium-browser', 'chrome'];
  const onPath = (process.env.PATH ?? '').split(path.delimiter).filter(Boolean)
    .flatMap((dir) => names.map((name) => path.join(dir, name)));
  const found = [...(process.platform === 'darwin' ? mac : []), ...onPath, '/opt/google/chrome/chrome', '/snap/bin/chromium']
    .find(isExecutable);
  if (!found) throw new UsageError('Chrome or Chromium not found. Pass --chrome <path> or set CHROME_BIN');
  return found;
}

function isExecutable(file) {
  try {
    fs.accessSync(file, fs.constants.X_OK);
    return fs.statSync(file).isFile();
  } catch {
    return false;
  }
}

class Browser {
  constructor() {
    this.profile = fs.mkdtempSync(path.join(os.tmpdir(), 'studio-render-'));
    this.pending = new Map();
    this.nextId = 0;
    this.onEvent = () => {};
  }

  async start(binary, extraArgs = []) {
    const args = ['--headless=new', '--enable-unsafe-swiftshader', '--no-first-run', '--no-default-browser-check',
      '--disable-extensions', '--disable-background-networking', '--hide-scrollbars', '--mute-audio',
      '--remote-debugging-port=0', `--user-data-dir=${this.profile}`, ...extraArgs, 'about:blank'];
    // Chrome refuses to start as root with its sandbox, which is how most Linux containers run.
    if (process.platform === 'linux' && process.getuid?.() === 0) args.unshift('--no-sandbox');
    const env = { ...process.env };
    delete env.SFFWIKI_TOKEN;
    this.process = spawn(binary, args, { stdio: 'ignore', env });
    this.exited = new Promise((resolve) => {
      this.process.once('exit', resolve);
      this.process.once('error', (error) => { this.spawnError = error; resolve(); });
    });
    void this.exited.then(() => { this.hasExited = true; this.rejectPending(new Error('Chrome exited unexpectedly')); });

    const portFile = path.join(this.profile, 'DevToolsActivePort');
    const deadline = Date.now() + CDP_TIMEOUT_MS;
    let port;
    while (!port) {
      if (this.hasExited) throw new Error(`Chrome did not start${this.spawnError ? `: ${this.spawnError.message}` : ''}`);
      if (Date.now() > deadline) throw new Error('Chrome did not open its debugging port in time');
      await sleep(50);
      if (fs.existsSync(portFile)) port = fs.readFileSync(portFile, 'utf8').split('\n')[0].trim();
    }
    const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`, { signal: AbortSignal.timeout(CDP_TIMEOUT_MS) })).json();
    const page = pages.find((entry) => entry.type === 'page');
    if (!page) throw new Error('Chrome has no page to control');
    this.socket = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Chrome WebSocket timed out')), CDP_TIMEOUT_MS);
      this.socket.onopen = () => { clearTimeout(timer); resolve(); };
      timer.unref();
      this.socket.onerror = () => reject(new Error('could not connect to Chrome'));
    });
    this.socket.onclose = () => this.rejectPending(new Error('lost the connection to Chrome'));
    this.socket.onmessage = ({ data }) => {
      const message = JSON.parse(data);
      if (!message.id) return this.onEvent(message.method, message.params);
      const call = this.pending.get(message.id);
      this.pending.delete(message.id);
      clearTimeout(call?.timer);
      if (message.error) call?.reject(new Error(`${call.method}: ${message.error.message}`));
      else call?.resolve(message.result);
    };
  }

  call(method, params = {}) {
    return new Promise((resolve, reject) => {
      if (this.socket?.readyState !== WebSocket.OPEN) return reject(new Error('lost the connection to Chrome'));
      const id = ++this.nextId;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`${method} timed out`));
      }, CDP_TIMEOUT_MS);
      this.pending.set(id, { method, resolve, reject, timer });
      this.socket.send(JSON.stringify({ id, method, params }));
    });
  }

  async evaluate(expression) {
    const { result, exceptionDetails } = await this.call('Runtime.evaluate', {
      expression, awaitPromise: true, returnByValue: true,
    });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  }

  rejectPending(error) {
    for (const call of this.pending.values()) {
      clearTimeout(call.timer);
      call.reject(error);
    }
    this.pending.clear();
  }

  async close() {
    if (this.process && !this.hasExited) {
      await Promise.race([this.call('Browser.close').catch(() => {}), sleep(2000)]);
      await Promise.race([this.exited, sleep(3000)]);
      if (!this.hasExited) {
        this.process.kill('SIGKILL');
        await Promise.race([this.exited, sleep(2000)]);
      }
    }
    this.socket?.close();
    this.removeProfile();
  }

  /** Synchronous last resort for signals. */
  kill() {
    if (this.process && !this.hasExited) this.process.kill('SIGKILL');
    this.removeProfile();
  }

  removeProfile() {
    // Helper processes can still be flushing files for a moment after the browser exits.
    fs.rmSync(this.profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
  }
}

// --- local build ---------------------------------------------------------------------------------

const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp',
  '.glb': 'model/gltf-binary', '.wasm': 'application/wasm', '.woff2': 'font/woff2',
};

/** Serves `dist` under the base path it was built for and forwards read-only API requests. */
async function serveDist(dist, apiBase) {
  const root = fs.realpathSync(dist);
  const index = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
  const base = /(?:src|href)="(\/(?:[^"/]+\/)*)assets\//.exec(index)?.[1] ?? '/';

  const respond = (res, status, body, type = 'text/plain') => {
    res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' });
    res.end(body);
  };
  const handle = async (req, res) => {
    if (req.method !== 'GET' && req.method !== 'HEAD') return respond(res, 405, 'read-only');
    const url = new URL(req.url, 'http://localhost');
    if (!url.pathname.startsWith(base)) return respond(res, 404, 'not found');
    const relative = url.pathname.slice(base.length);
    if (relative.startsWith('api/studio/')) {
      const headers = { Accept: 'application/json' };
      if (req.headers.authorization) headers.Authorization = req.headers.authorization;
      const upstream = await fetch(new URL(relative + url.search, apiBase), {
        method: req.method, headers, redirect: 'error', signal: AbortSignal.timeout(CDP_TIMEOUT_MS),
      });
      return respond(res, upstream.status, Buffer.from(await upstream.arrayBuffer()),
        upstream.headers.get('content-type') ?? undefined);
    }
    const candidate = path.resolve(root, decodeURIComponent(relative) || 'index.html');
    const file = fs.existsSync(candidate) ? fs.realpathSync(candidate) : candidate;
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      return respond(res, 404, 'not found');
    }
    respond(res, 200, fs.readFileSync(file), MIME[path.extname(file).toLowerCase()] ?? 'application/octet-stream');
  };
  const server = http.createServer((req, res) => {
    handle(req, res).catch((error) => (res.headersSent ? res.destroy() : respond(res, 502, error.message)));
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return {
    url: `http://127.0.0.1:${server.address().port}${base}`,
    close: () => { server.closeAllConnections(); server.close(); },
  };
}

// --- checks --------------------------------------------------------------------------------------

/** Never send the token in clear text to another machine. */
export function mayReceiveToken(url) {
  const { origin, hostname } = httpUrl(url, 'token destination');
  return origin === new URL(DEFAULT_BASE).origin || ['localhost', '127.0.0.1', '[::1]'].includes(hostname);
}

const LARGEST_CANVAS = `[...document.querySelectorAll('canvas')]
  .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0]`;

/** Runs in the page. A model that downloads but cannot be parsed is only reported in the page itself. */
const visibleErrors = () => [...document.querySelectorAll('[role="alert"], .viewport-overlay.error')]
  .filter((element) => element.getClientRects().length > 0)
  .map((element) => element.textContent.trim()).filter(Boolean);

const describeCanvas = () => {
  const canvas = globalThis.__renderCheckCanvas;
  if (!canvas) return null;
  const rect = canvas.getBoundingClientRect();
  const x = Math.max(0, rect.left);
  const y = Math.max(0, rect.top);
  const gl = canvas.getContext('webgl2') ?? canvas.getContext('webgl');
  return {
    x, y,
    width: Math.max(0, Math.min(innerWidth, rect.right) - x),
    height: Math.max(0, Math.min(innerHeight, rect.bottom) - y),
    webgl: Boolean(gl),
    contextLost: gl?.isContextLost() ?? false,
  };
};

/** Runs in the page: a WebGL canvas cannot be read back after its frame, but a screenshot of it can. */
const measurePixels = async (base64) => {
  const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
  const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
  const { width, height } = bitmap;
  const context = new OffscreenCanvas(width, height).getContext('2d');
  context.drawImage(bitmap, 0, 0);
  const { data } = context.getImageData(0, 0, width, height);
  const colors = new Set();
  let sum = 0;
  let squares = 0;
  for (let i = 0; i < data.length; i += 4) {
    const luma = 0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
    sum += luma;
    squares += luma * luma;
    if (colors.size < 4096) colors.add((data[i] << 16) | (data[i + 1] << 8) | data[i + 2]);
  }
  const count = data.length / 4;
  const mean = sum / count;
  return { lumaMean: mean, lumaStdDev: Math.sqrt(Math.max(0, squares / count - mean * mean)), colors: colors.size };
};

async function inspectCanvas(browser) {
  await browser.evaluate(`void (globalThis.__renderCheckCanvas = ${LARGEST_CANVAS})`);
  const canvas = await browser.evaluate(`(${describeCanvas})()`);
  if (!canvas || canvas.width < 1 || canvas.height < 1) return canvas;
  // Page controls overlap the canvas and would hide a blank render, so measure the canvas alone.
  await browser.evaluate(`(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync('* { visibility: hidden !important } [data-render-check] { visibility: visible !important }');
    globalThis.__renderCheckCanvas.setAttribute('data-render-check', '');
    globalThis.__renderCheckSheet = sheet;
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  })()`);
  const { x, y, width, height } = canvas;
  const { data } = await browser.call('Page.captureScreenshot', { format: 'png', clip: { x, y, width, height, scale: 1 } });
  await browser.evaluate(`(() => {
    globalThis.__renderCheckCanvas.removeAttribute('data-render-check');
    document.adoptedStyleSheets = document.adoptedStyleSheets.filter((sheet) => sheet !== globalThis.__renderCheckSheet);
  })()`);
  return { ...canvas, ...await browser.evaluate(`(${measurePixels})('${data}')`) };
}

/** Favicons say nothing about the render, and Chrome asks for them on its own. */
const isFavicon = (url) => /\/favicon\.\w+$/.test(new URL(url).pathname);
const isModelUrl = (url) => /\.glb$/i.test(new URL(url).pathname) || /\/submissions\/[\w-]+\/file$/.test(new URL(url).pathname);
const describeArg = (arg) => String(arg.value ?? arg.description ?? arg.unserializableValue ?? arg.type);

/** Collects what goes wrong on one page and tracks when it is done loading. */
class PageLog {
  issues = [];
  requests = new Map();
  models = new Map();
  lastActivity = Date.now();

  add(kind, message) {
    const text = message.replace(/\s+/g, ' ').trim().slice(0, 500);
    if (!this.issues.some((issue) => issue.kind === kind && issue.message === text)) this.issues.push({ kind, message: text });
  }

  handle(method, params) {
    if (method === 'Runtime.exceptionThrown') {
      const { exceptionDetails: details } = params;
      this.add('exception', details.exception?.description ?? details.text);
    } else if (method === 'Runtime.consoleAPICalled' && (params.type === 'error' || params.type === 'assert')) {
      this.add('console', params.args.map(describeArg).join(' '));
    } else if (method === 'Network.requestWillBeSent') {
      if (/^https?:/.test(params.request.url) && !isFavicon(params.request.url)) this.requests.set(params.requestId, params.request.url);
    } else if (method === 'Network.responseReceived') {
      const { status, url } = params.response;
      if (!/^https?:/.test(url) || isFavicon(url)) return;
      if (status >= 400) this.add('http', `${status} ${url}`);
      if (isModelUrl(url)) this.models.set(params.requestId, { url, status, loaded: false });
    } else if (method === 'Network.loadingFinished' || method === 'Network.loadingFailed') {
      const url = this.requests.get(params.requestId);
      this.requests.delete(params.requestId);
      const model = this.models.get(params.requestId);
      if (method === 'Network.loadingFinished') {
        if (model) model.loaded = model.status < 400;
      } else if (params.canceled) {
        this.models.delete(params.requestId); // the page moved on, for example to a published case
      } else if (url && params.errorText !== 'net::ERR_ABORTED') {
        this.add('network', `${params.errorText} ${url}`);
      }
    } else {
      return;
    }
    this.lastActivity = Date.now();
  }

  modelLoaded(expectedUrl) {
    return [...this.models.values()].some((model) => model.loaded && (!expectedUrl || model.url === expectedUrl));
  }

  isIdle(ms = 500) {
    return this.requests.size === 0 && Date.now() - this.lastActivity > ms;
  }
}

/** The draft's record, or null when it cannot be read; the page then reports the reason itself. */
async function readDraft(target, token) {
  try {
    const response = await fetch(`${target.baseUrl}api/studio/submissions/${target.previewId}`, {
      redirect: 'error', headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: AbortSignal.timeout(CDP_TIMEOUT_MS),
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

export async function checkTarget(browser, target, options, token) {
  const log = new PageLog();
  await browser.call('Page.navigate', { url: 'about:blank' });

  // The token goes to this one draft only, not to every request the page makes.
  const draftPath = target.previewId && `/api/studio/submissions/${target.previewId}`;
  const { origin } = new URL(target.url);
  const draftUrl = draftPath && new URL(draftPath.slice(1), target.baseUrl).href;
  const draftToken = draftPath && mayReceiveToken(target.url) ? token : '';
  const draft = draftPath ? await readDraft(target, draftToken) : null;
  if (draftPath && !draft) log.add('model', 'could not read the requested preview');
  // `?preview=` keeps showing the default case for a case draft, so a broken one would pass. Open the draft
  // in the embed viewer instead, by answering that page's catalog lookup with the draft's own file.
  const lookup = draft?.category === 'case' && {
    found: true, kind: 'case', id: target.previewId, name: draft.wikiTitle, wikiTitle: draft.wikiTitle,
    glbUrl: `${draftPath}/file`, fileSizeBytes: draft.fileSizeBytes, finishes: [], fixedParts: [],
  };
  const url = lookup
    ? `${target.baseUrl}?${new URLSearchParams({ embed: 'case', autoload: '1', autorotate: '0', case: target.previewId })}`
    : target.url;
  const patterns = [
    ...(draftToken ? [{ urlPattern: `${origin}*${draftPath}*` }] : []),
    ...(lookup ? [{ urlPattern: `${origin}*/api/studio/asset-by-page*` }] : []),
  ];
  if (patterns.length) await browser.call('Fetch.enable', { patterns });
  browser.onEvent = (method, params) => {
    if (method !== 'Fetch.requestPaused') return log.handle(method, params);
    const headers = Object.entries(params.request.headers).map(([name, value]) => ({ name, value }));
    const requested = new URL(params.request.url);
    if (lookup && requested.href.split('?')[0] === new URL('api/studio/asset-by-page', target.baseUrl).href) {
      browser.call('Fetch.fulfillRequest', {
        requestId: params.requestId, responseCode: 200,
        responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
        body: Buffer.from(JSON.stringify(lookup)).toString('base64'),
      }).catch(() => {});
      return;
    }
    if (draftToken && params.request.method === 'GET' &&
        [draftUrl, `${draftUrl}/file`].includes(requested.href)) {
      headers.push({ name: 'Authorization', value: `Bearer ${draftToken}` });
    }
    browser.call('Fetch.continueRequest', { requestId: params.requestId, headers }).catch(() => {});
  };

  // The default build can finish even when the requested draft fails.
  const modelLoaded = () => log.modelLoaded(draftUrl && `${draftUrl}/file`);

  let canvas = null;
  let screenshot = null;
  try {
    const { errorText } = await browser.call('Page.navigate', { url });
    if (errorText) {
      log.add('network', `${errorText} ${url}`);
    } else {
      const deadline = Date.now() + options['timeout-ms'];
      const isReady = async () => log.isIdle() && (!target.needsModel || modelLoaded()) &&
        await browser.evaluate(`Boolean(document.readyState === 'complete' && ${LARGEST_CANVAS} &&
          !document.querySelector('[aria-busy="true"]'))`);
      // A downloaded model may still be decoding, which makes no requests.
      const isStalled = () => log.isIdle(STALLED_MS) && !modelLoaded();
      let ready = await isReady();
      while (!ready && Date.now() < deadline && !isStalled()) {
        await sleep(200);
        ready = await isReady();
      }
      if (!ready) log.add('timeout', 'the page did not finish loading');
      await sleep(options['wait-ms']);

      const { data } = await browser.call('Page.captureScreenshot', {
        format: options.format, ...(options.format === 'png' ? {} : { quality: 82 }),
      });
      screenshot = path.join(options['out-dir'], `${target.name}.${options.format === 'jpeg' ? 'jpg' : options.format}`);
      fs.writeFileSync(screenshot, Buffer.from(data, 'base64'));
      for (const message of await browser.evaluate(`(${visibleErrors})()`) ?? []) log.add('page', message);
      canvas = await inspectCanvas(browser);
      if (!canvas) log.add('canvas', 'no canvas on the page');
      else if (canvas.contextLost) log.add('canvas', 'the WebGL context was lost');
      else if (!canvas.webgl) log.add('canvas', 'the canvas has no WebGL context');
      else if (!hasVisibleContent(canvas)) {
        log.add('canvas', `the canvas looks blank (luma stddev ${canvas.lumaStdDev?.toFixed(2)}, ${canvas.colors} colors)`);
      }
      if (target.needsModel && !modelLoaded()) log.add('model', 'the 3D model did not finish loading');
    }
  } catch (error) {
    if (browser.hasExited) throw error;
    log.add('browser', error.message);
  } finally {
    browser.onEvent = () => {};
    if (patterns.length && !browser.hasExited) await browser.call('Fetch.disable').catch(() => {});
  }
  return {
    name: target.name, url, ok: log.issues.length === 0,
    screenshot, canvas, models: [...log.models.values()], issues: log.issues,
  };
}

function printResult(result) {
  console.log(`${result.ok ? 'PASS' : 'FAIL'}  ${result.name}  ${result.url}`);
  for (const { url, status, loaded } of result.models) console.log(`      model ${status}${loaded ? '' : ' (incomplete)'} ${url}`);
  const { canvas } = result;
  if (canvas?.colors) {
    console.log(`      canvas ${Math.round(canvas.width)}x${Math.round(canvas.height)}, luma stddev ${canvas.lumaStdDev.toFixed(1)}, ${canvas.colors} colors`);
  }
  if (result.screenshot) console.log(`      screenshot ${result.screenshot}`);
  for (const { kind, message } of result.issues) console.log(`      [${kind}] ${message}`);
}

async function main() {
  const options = readOptions(process.argv.slice(2));
  if (options.help) {
    console.log(HELP);
    return EXIT.ok;
  }
  if (typeof WebSocket === 'undefined') throw new UsageError('Node 22 or newer is required');
  const binary = findChrome(options.chrome);
  options['out-dir'] = path.resolve(options['out-dir']);
  try {
    fs.mkdirSync(options['out-dir'], { recursive: true });
  } catch (error) {
    throw new UsageError(`cannot create --out-dir: ${error.message}`);
  }

  let token = process.env.SFFWIKI_TOKEN?.trim() ?? '';
  const results = [];
  let server;
  const browser = new Browser();
  const onSignal = (signal) => {
    browser.kill();
    process.exit(128 + os.constants.signals[signal]);
  };
  process.once('SIGINT', onSignal);
  process.once('SIGTERM', onSignal);
  try {
    if (options.dist !== undefined) {
      server = await serveDist(options.dist, options['api-base']);
      if (!mayReceiveToken(options['api-base'])) token = '';
    }
    // The model CDN only allows the live site's origin, so a loopback page could not load community models.
    await browser.start(binary, server ? ['--disable-web-security'] : []);
    for (const domain of ['Page', 'Runtime', 'Network']) await browser.call(`${domain}.enable`);
    await browser.call('Emulation.setDeviceMetricsOverride', {
      width: options.width, height: options.height, deviceScaleFactor: 1, mobile: false,
    });
    for (const target of buildTargets(options, server?.url ?? options['base-url'])) {
      const result = await checkTarget(browser, target, options, token);
      results.push(result);
      if (!options.json) printResult(result);
    }
  } finally {
    server?.close();
    await browser.close();
    process.off('SIGINT', onSignal);
    process.off('SIGTERM', onSignal);
  }
  const ok = results.every((result) => result.ok);
  if (options.json) console.log(JSON.stringify({ ok, results }, null, 2));
  return ok ? EXIT.ok : EXIT.failed;
}

async function run() {
  try {
    process.exitCode = await main();
  } catch (error) {
    const usage = error instanceof UsageError;
    if (process.argv.includes('--json')) console.log(JSON.stringify({ ok: false, error: error.message }, null, 2));
    else console.error(`error: ${error.message}${usage ? '\nRun with --help for usage.' : ''}`);
    process.exitCode = usage ? EXIT.usage : EXIT.failed;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) await run();
